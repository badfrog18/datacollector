"""Aufbewahrung und Verdichtung je Schreibziel (opt-in).

Rohwerte bleiben N Tage. Danach fasst der Collector sie zu Mittelwerten zusammen (1/5/15 min oder 1 h),
optional ab M Tagen zu Stundenmitteln, und löscht auf Wunsch alles, was älter als K Tage ist.

Die verdichteten Werte landen in derselben Tabelle bzw. derselben InfluxDB-Serie (gleiches Measurement,
gleiche Tags, gleiches Feld) mit dem Zeitstempel am Anfang des Intervalls. Für jeden Zeitraum gibt es also
entweder Rohwerte oder verdichtete Werte, nie beides: Verlauf, Zählerbalken und Grafana-Dashboards
funktionieren ohne Änderung weiter.

Je Wert:
* Zahl: Mittelwert. Zähler (Variablen mit Zähler-Einstellung): Höchstwert, damit Verbrauch stimmt.
* InfluxDB: Ganzzahl-Felder bleiben Ganzzahl (gerundeter Mittelwert), Bool/Text = letzter Wert.
* SQL Zeilenformat: Textzeilen (wert_text) bleiben unverändert. Bool ist als 1/0 gespeichert -> Anteil.
* SQL Spaltenformat: Textspalten = ein Wert je Intervall (MAX).

Sicherheit: Es läuft erst, wenn ein Admin die Vorschau gesehen und bestätigt hat. Jede Änderung an den
Einstellungen oder am Ziel (Server, Datenbank, Bucket, Tabelle) braucht eine neue Bestätigung.
SQL: Lesen, Löschen und Einfügen eines Abschnitts laufen in einer Transaktion. InfluxDB kennt keine
Transaktion: die verdichteten Werte werden vor dem Löschen auf die Platte geschrieben (Journal) und nach
einem Absturz zuerst nachgeschrieben.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import threading
import time

from . import diag, store
from .plugins.base import Field

log = logging.getLogger(__name__)

INTERVALS = {"1 min": 60, "5 min": 300, "15 min": 900, "1 h": 3600}
CHUNK_S = 6 * 3600          # Abschnitt je Verdichtungsschritt (UTC 0/6/12/18 Uhr)
RUN_EVERY_S = 3600          # regulärer Lauf je Ziel
TICK_S = 600                # Prüfintervall der Schleife
START_DELAY_S = 120         # nach dem Start erst Ruhe
BUDGET_S = 600              # höchstens so lange je Ziel und Lauf, Rest beim nächsten Mal
RESCAN_S = 7 * 86400        # wöchentlich alles erneut prüfen (z. B. spät nachgeschriebener Puffer)
MAX_DAYS = 36500
SELFTEST = "datacollector_selftest"

FIELDS = [
    Field("ret_enabled", "Aufbewahrung und Verdichtung", "bool", False,
          help="Alte Rohwerte zu Mittelwerten zusammenfassen. Läuft erst nach Vorschau und Bestätigung."),
    Field("ret_raw_days", "Rohwerte behalten (Tage)", "number", 30),
    Field("ret_step", "Danach verdichten auf", "select", "1 min", options=list(INTERVALS),
          help="Mittelwert je Intervall; Zähler: Höchstwert"),
    Field("ret_hour_days", "Stundenmittel ab (Tage, 0 = aus)", "number", 365),
    Field("ret_delete_days", "Löschen nach (Tage, 0 = nie)", "number", 0,
          help="Löscht alle Werte dieses Ziels, die älter sind"),
]
LOCATION_KEYS = ("file", "url", "org", "bucket", "host", "port", "instance", "database", "table", "split", "prefix", "layout")


class RetentionError(Exception):
    """Ungültige Einstellung oder Verdichtung nicht möglich; der Text wird angezeigt."""

    pass


def _days(v, default):
    """Anzahl Tage prüfen, leer ergibt die Vorgabe. Nur ganze Tage."""
    if v is None or v == "":
        return default
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise RetentionError(f"Ungültige Anzahl Tage: {v}")
    if f != f or f < 0 or f > MAX_DAYS or f != int(f):
        raise RetentionError(f"Ungültige Anzahl Tage: {v}")
    return int(f)


def cfg(params: dict) -> dict:
    """Einstellungen aus den Ziel-Parametern lesen und prüfen (RetentionError bei Unsinn)."""
    p = params or {}
    c = {"enabled": bool(p.get("ret_enabled")), "raw_days": _days(p.get("ret_raw_days"), 30),
         "step": p.get("ret_step") or "1 min", "hour_days": _days(p.get("ret_hour_days"), 0),
         "delete_days": _days(p.get("ret_delete_days"), 0)}
    if c["step"] not in INTERVALS:
        raise RetentionError(f"Ungültiges Intervall: {c['step']}")
    c["interval"] = INTERVALS[c["step"]]
    if not c["enabled"]:
        return c
    if c["raw_days"] < 1:
        raise RetentionError("Rohwerte mindestens 1 Tag behalten")
    if c["hour_days"] and c["interval"] < 3600 and c["hour_days"] <= c["raw_days"]:
        raise RetentionError("„Stundenmittel ab“ muss größer sein als „Rohwerte behalten“")
    if c["delete_days"] and c["delete_days"] <= max(c["raw_days"], c["hour_days"]):
        raise RetentionError("„Löschen nach“ muss größer sein als die anderen Tage (oder 0 = nie)")
    return c


def stages(c: dict) -> list[tuple[int, int]]:
    """[(alter_tage, intervall_s)], gröbste Stufe zuerst."""
    out = [(c["raw_days"], c["interval"])]
    if c["hour_days"] and c["interval"] < 3600:
        out.insert(0, (c["hour_days"], 3600))
    return out


def fingerprint(t: dict) -> str:
    """Kennung der bestätigten Einstellung: Zieltyp, Ort der Daten und Aufbewahrungs-Werte."""
    c = cfg(t["params"])
    loc = {k: str(t["params"].get(k) or "").strip() for k in LOCATION_KEYS}
    raw = json.dumps({"type": t["type"], "loc": loc, "cfg": {k: c[k] for k in ("raw_days", "interval", "hour_days",
                                                                             "delete_days")}}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _ok_key(tid):
    """Einstellung mit dem Fingerabdruck, den der Benutzer bestätigt hat."""
    return f"retention_ok:{int(tid)}"


def _state_key(tid):
    """Einstellung mit dem Stand der Läufe (Wasserstände, Fehler, Summen)."""
    return f"retention_state:{int(tid)}"


def _journal_key(tid):
    """Einstellung: Verweis auf ein offenes Journal nach einem Abbruch."""
    return f"retention_journal:{int(tid)}"


def _journal_path(tid):
    """Datei mit den verdichteten Werten, die noch geschrieben werden müssen."""
    from .targets import buffer_dir
    return os.path.join(buffer_dir(), f"verdichtung_{int(tid)}.json")


def confirmed(t: dict) -> bool:
    """Hat der Benutzer genau diese Einstellungen bestätigt? Ohne Bestätigung wird nichts gelöscht."""
    try:
        return store.get_setting(_ok_key(t["id"])) == fingerprint(t)
    except RetentionError:
        return False


def confirm(t: dict, fp: str):
    """Einstellungen nach der Vorschau bestätigen. fp muss zu dem passen, was gespeichert ist, sonst hätte er
    etwas anderes gesehen."""
    cur = fingerprint(t)
    if not cfg(t["params"])["enabled"]:
        raise RetentionError("Aufbewahrung ist bei diesem Ziel nicht eingeschaltet (erst speichern)")
    if fp != cur:
        raise RetentionError("Einstellungen haben sich seit der Vorschau geändert. Bitte Vorschau neu laden.")
    store.set_setting(_ok_key(t["id"]), cur)
    st = state(t["id"])
    st.update(error=None, wm={})   # neu bestätigte Einstellung: alles prüfen
    _save_state(t["id"], st)
    wake(t["id"])


def forget(tid):
    """Ziel gelöscht: Zustand entfernen (Journal bleibt, falls noch Daten darin warten)."""
    for k in (_ok_key(tid), _state_key(tid)):
        store.set_setting(k, None)


def state(tid) -> dict:
    """Stand der Läufe eines Ziels; wm = Wasserstände, bis wohin schon verdichtet ist."""
    return store.get_setting(_state_key(tid), None) or {"wm": {}}


def _save_state(tid, st):
    store.set_setting(_state_key(tid), st)


def info(t: dict) -> dict:
    """Einstellungen, Bestätigung und letzter Lauf für die Oberfläche."""
    try:
        c, err = cfg(t["params"]), None
        fp = fingerprint(t)
    except RetentionError as e:
        c, err, fp = None, str(e), None
    st = state(t["id"])
    ok = store.get_setting(_ok_key(t["id"]))
    return {"cfg": c, "invalid": err, "fingerprint": fp, "confirmed": bool(fp) and ok == fp,
            "changed": bool(ok) and ok != fp, "running": _running == t["id"],
            "journal": bool(store.get_setting(_journal_key(t["id"]))),
            **{k: st.get(k) for k in ("last_run", "last_ok", "error", "backlog", "last", "total")}}


def last_errors() -> dict[int, str]:
    """Fehler je Ziel für die Überwachung, nur wo die Aufbewahrung wirklich läuft."""
    out = {}
    for t in store.list_targets():
        if t.get("enabled") and confirmed(t) and cfg(t["params"])["enabled"]:
            e = state(t["id"]).get("error")
            if e:
                out[t["id"]] = e
    return out


def _meters() -> set[tuple[str, str]]:
    """(Verbindung, Variable) aller Zähler. Bei ihnen zählt der Höchstwert, ein Mittel würde den Zählerstand
    verfälschen."""
    from . import meter
    out = set()
    for c in store.list_connections():
        for v in store.list_variables(c["id"]):
            if meter.active(v.get("meter")):
                out.add((c["name"], v["name"]))
    return out


def _measurements() -> set[str]:
    """Alle verwendeten Measurements, um bei „eine Tabelle je Measurement“ die Tabellen zu finden."""
    out = set()
    for c in store.list_connections():
        cm = c.get("measurement") or c["name"]
        out.add(cm)
        for v in store.list_variables(c["id"]):
            out.add(v.get("measurement") or cm)
    return out


def _floor(ts: float, step: int) -> int:
    """Zeitpunkt auf den Beginn des Rasters abrunden."""
    return int(ts // step * step)


def _utc(ts: float) -> dt.datetime:
    return dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc)


# ================================================================= InfluxDB
class InfluxBackend:
    def __init__(self, tgt, tid):
        self.t = tgt
        self.tid = tid
        self.bucket = tgt.params["bucket"].strip()
        self.org = (tgt.params.get("org") or "").strip()
        self.client = tgt._client(timeout=120_000 if tgt.deadline is None else 30_000)

    def close(self):
        try:
            self.client.close()
        except Exception:
            pass

    @staticmethod
    def _s(x):
        # wie InfluxTarget: auch ${ entschärfen, Flux wertet ${…} in Zeichenketten sonst als Ausdruck aus
        return '"' + str(x).replace("\\", "\\\\").replace('"', '\\"').replace("${", "\\${") + '"'

    def _base(self, a, b):
        """Anfang jeder Flux-Abfrage. Nur Werte mit Tag connection, also vom Collector: Fremde Daten im
        selben Bucket bleiben unberührt."""
        return (f'import "types"\ndata = from(bucket: {self._s(self.bucket)})\n'
                f"  |> range(start: {int(a)}, stop: {int(b)})\n"
                f'  |> filter(fn: (r) => exists r.connection and r._measurement != "{SELFTEST}")\n')

    def _query(self, q):
        self.t.check_deadline()
        return self.client.query_api().query(q, org=self.org)

    def units(self):
        """Ein Bucket ist eine Einheit."""
        return [""]

    def oldest(self, unit, before):
        q = self._base(0, before) + 'data |> first() |> keep(columns: ["_time"]) |> group() |> min(column: "_time")'
        times = [r.get_time() for tb in self._query(q) for r in tb.records]
        return min(times).timestamp() if times else None

    def _count_windows(self, a, b, iv):
        """Raster mit mehr als einem Wert zählen. 0 heißt: schon verdichtet oder leer."""
        q = self._base(a, b) + (f"data |> aggregateWindow(every: {iv}s, fn: count, createEmpty: false)\n"
                                "  |> filter(fn: (r) => r._value > 1) |> group() |> count()")
        return sum(int(r.get_value() or 0) for tb in self._query(q) for r in tb.records)

    @staticmethod
    def _tags(rec):
        """Alle Tags eines Datensatzes, damit der verdichtete Wert in derselben Reihe landet."""
        return {k: str(v) for k, v in rec.values.items()
                if not k.startswith("_") and k not in ("result", "table") and v is not None}

    @staticmethod
    def _safe(*names):
        """Lassen sich die Namen gefahrlos in ein Lösch-Prädikat schreiben? Sonst wird die Reihe ausgelassen."""
        return all('"' not in n and "\\" not in n for n in names)

    def recover(self):
        """Journal eines abgebrochenen Laufs nachschreiben (Rohdaten waren evtl. schon gelöscht)."""
        j = store.get_setting(_journal_key(self.tid))
        if not j:
            return
        path = _journal_path(self.tid)
        try:
            with open(path, encoding="utf-8") as f:
                recs = json.load(f)
        except FileNotFoundError:
            recs = []
        log.warning("Verdichtung: Journal von %s gefunden, %d verdichtete Werte werden nachgeschrieben",
                    _utc(j.get("a", 0)).isoformat(), len(recs))
        self._write(recs)
        self._clear_journal()

    def _clear_journal(self):
        """Journal löschen, die Werte sind geschrieben."""
        store.set_setting(_journal_key(self.tid), None)
        try:
            os.remove(_journal_path(self.tid))
        except OSError:
            pass

    def _write(self, recs):
        for i in range(0, len(recs), 5000):
            self.t.write(recs[i:i + 5000])

    def compact(self, unit, a, b, iv, meters) -> tuple[int, int] | None:
        """Einen Zeitabschnitt verdichten. Liefert (Werte vorher, nachher) oder None, wenn nichts zu tun war.
        InfluxDB kennt keine Transaktion, deshalb sichert ein Journal die verdichteten Werte, bevor die
        alten gelöscht werden."""
        if not self._count_windows(a, b, iv):
            return None   # schon verdichtet oder leer
        num = ('data |> filter(fn: (r) => types.isType(v: r._value, type: "float") or '
               'types.isType(v: r._value, type: "int") or types.isType(v: r._value, type: "uint"))')
        oth = 'data |> filter(fn: (r) => types.isType(v: r._value, type: "bool") or types.isType(v: r._value, type: "string"))'
        aw = f'aggregateWindow(every: {iv}s, createEmpty: false, timeSrc: "_start", fn: '
        q = self._base(a, b) + (f'{num} |> {aw}mean) |> yield(name: "mean")\n'
                                f'{num} |> {aw}max) |> yield(name: "max")\n'
                                f'{oth} |> {aw}last) |> yield(name: "last")\n'
                                f'data |> count() |> group(columns: ["_measurement", "connection"]) |> sum() '
                                f'|> yield(name: "n")')
        vals: dict = {}
        n_raw = 0
        for tb in self._query(q):
            for r in tb.records:
                kind = r.values.get("result")
                if kind == "n":
                    n_raw += int(r.get_value() or 0)
                    continue
                tags = self._tags(r)
                m = r.get_measurement()
                if not self._safe(m, tags.get("connection", "")):
                    continue
                key = (m, tuple(sorted(tags.items())), int(r.get_time().timestamp() * 1000))
                vals.setdefault(key, {}).setdefault(r.get_field(), {})[kind] = r.get_value()
        recs, pairs = [], set()
        for (m, tags, ts), fields in vals.items():
            tg = dict(tags)
            out = {}
            for f, v in fields.items():
                if "last" in v:
                    out[f] = v["last"]
                    continue
                mx, mean = v.get("max"), v.get("mean")
                if mx is None and mean is None:
                    continue
                val = mx if (tg.get("connection"), f) in meters or mean is None else mean
                out[f] = int(round(val)) if isinstance(mx, int) and not isinstance(mx, bool) else float(val)
            if out:
                recs.append({"measurement": m, "tags": tg, "fields": out, "ts_ms": ts})
                pairs.add((m, tg.get("connection", "")))
        if not recs:
            return None
        # 1. Journal auf die Platte, 2. löschen, 3. schreiben, 4. Journal weg
        path = _journal_path(self.tid)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(recs, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        store.set_setting(_journal_key(self.tid), {"a": a, "b": b, "iv": iv})
        start, stop = _utc(a), _utc(b) - dt.timedelta(microseconds=1)
        api = self.client.delete_api()
        for m, conn in sorted(pairs):
            api.delete(start, stop, f"_measurement={self._s(m)} AND connection={self._s(conn)}",
                       bucket=self.bucket, org=self.org)
        self._write(recs)
        self._clear_journal()
        return n_raw, sum(len(r["fields"]) for r in recs)

    def purge(self, unit, before) -> int:
        """Alles vor before löschen, je Measurement und Verbindung, damit fremde Daten im Bucket bleiben."""
        q = self._base(0, before) + 'data |> first() |> keep(columns: ["_measurement", "connection"])'
        pairs = {(r.get_measurement(), str(r.values.get("connection"))) for tb in self._query(q) for r in tb.records}
        api = self.client.delete_api()
        n = 0
        for m, conn in sorted(pairs):
            if self._safe(m, conn):
                api.delete(_utc(0), _utc(before) - dt.timedelta(microseconds=1),
                           f"_measurement={self._s(m)} AND connection={self._s(conn)}", bucket=self.bucket, org=self.org)
                n += 1
        return n

    def preview(self, cutoffs: dict) -> list[dict]:
        """Anzahl betroffener Werte je Grenze, ohne etwas zu ändern."""
        out = []
        oldest = self.oldest("", time.time())
        for label, ts in cutoffs.items():
            q = self._base(0, ts) + 'data |> count() |> group() |> sum()'
            n = sum(int(r.get_value() or 0) for tb in self._query(q) for r in tb.records)
            out.append({"what": label, "before": ts, "values": n})
        return [{"unit": self.bucket, "oldest": oldest, "items": out}]


# ====================================================================== SQL
class SqlBackend:
    def __init__(self, tgt, tid):
        self.t = tgt
        self.tid = tid

    def close(self):
        self.t.close()

    def recover(self):
        """Nichts nachzuholen: Verdichtet wird in einer Transaktion."""
        pass

    def _cur(self):
        """Verbindung und Cursor mit den nötigen Sitzungseinstellungen."""
        self.t.check_deadline()
        c = self.t._conn()
        cur = c.cursor()
        # Vorschau: mit der Zeitgrenze für Leseabfragen; die Verdichtung selbst darf länger dauern
        (self.t._prepare_session if self.t.deadline is None else self.t._read_session)(cur)
        return c, cur

    def units(self):
        """Vorhandene Tabellen. Für neue Measurements gibt es vielleicht noch keine, deshalb die
        Probeabfrage."""
        if self.t.split:
            names = {self.t.table_for(m) for m in _measurements()}
        else:
            names = {self.t.table}
        out = []
        for n in sorted(names):
            c, cur = self._cur()
            try:
                cur.execute(f"SELECT 1 FROM {self.t.q(n)} WHERE 1=0")
                cur.fetchall()
                out.append(n)
            except Exception:
                pass
            finally:
                cur.close()
                c.rollback()
        return out

    def _p(self, ts):
        """Unix-Sekunden als Zeit-Parameter der jeweiligen Datenbank."""
        return self.t._ts(ts * 1000)

    @staticmethod
    def _epoch(v):
        """Zeitwert der Datenbank in Unix-Sekunden; ohne Zeitzone ist es UTC."""
        if v is None:
            return None
        if v.tzinfo is None:
            v = v.replace(tzinfo=dt.timezone.utc)
        return v.timestamp()

    def oldest(self, unit, before):
        c, cur = self._cur()
        try:
            cur.execute(f"SELECT MIN(zeit) FROM {self.t.q(unit)} WHERE zeit < {self.t.paramstyle}", (self._p(before),))
            return self._epoch(cur.fetchone()[0])
        finally:
            cur.close()
            c.rollback()

    def compact(self, unit, a, b, iv, meters):
        """Einen Zeitabschnitt einer Tabelle in einer Transaktion verdichten. Liefert (Zeilen vorher,
        nachher) oder None, wenn nichts zu tun war."""
        t, ph, q = unit, self.t.paramstyle, self.t.q
        bucket = f"FLOOR({self.t.epoch_sql} / {iv}) * {iv}"
        tg = self.t.tags_group_sql
        c, cur = self._cur()
        try:
            rng = (self._p(a), self._p(b))
            if not self.t.wide:
                where = f"WHERE zeit >= {ph} AND zeit < {ph} AND wert_num IS NOT NULL"
                cur.execute(f"SELECT COUNT(*) FROM {q(t)} {where}", rng)
                n = int(cur.fetchone()[0] or 0)
                if n < 2:
                    return None
                unit = "einheit" in self.t._existing_cols(cur, t)   # Spalte seit v0.24
                cur.execute(f"SELECT measurement, verbindung, feld, {tg}, {bucket}, AVG(wert_num), MAX(wert_num)"
                            f"{', MAX(einheit)' if unit else ''} "
                            f"FROM {q(t)} {where} GROUP BY measurement, verbindung, feld, {tg}, {bucket}", rng)
                groups = cur.fetchall()
                if len(groups) >= n:
                    return None   # jede Gruppe hat nur einen Wert: schon verdichtet
                rows = []
                for meas, verb, feld, tags, ts, avg, mx, *u in groups:
                    val = mx if (verb, feld) in meters else avg
                    rows.append((self._p(float(ts)), meas, verb, feld, float(val), None, self._tags(tags), *u))
                names = "zeit, measurement, verbindung, feld, wert_num, wert_text, tags" + (", einheit" if unit else "")
                self._replace(c, cur, t, where, rng, [x.strip() for x in names.split(",")], rows)
                return n, len(rows)
            cols = self.t._existing_cols(cur, t)
            text = self.t._text_cols.get(t, set())
            data = [(low, real) for low, real in cols.items() if low not in ("id", "zeit", "verbindung", "tags")]
            if not data:
                return None
            where = f"WHERE zeit >= {ph} AND zeit < {ph}"
            cur.execute(f"SELECT COUNT(*) FROM {q(t)} {where}", rng)
            n = int(cur.fetchone()[0] or 0)
            if n < 2:
                return None
            sel = []
            for low, real in data:
                if low in text:
                    sel.append(f"MAX({q(real)})")
                else:
                    sel += [f"AVG({q(real)})", f"MAX({q(real)})"]
            cur.execute(f"SELECT verbindung, {tg}, {bucket}, {', '.join(sel)} FROM {q(t)} {where} "
                        f"GROUP BY verbindung, {tg}, {bucket}", rng)
            groups = cur.fetchall()
            if len(groups) >= n:
                return None
            # Feldnamen der Zähler -> Spaltenname (je Verbindung)
            meter_cols = {(conn, self.t.col_for(f)) for conn, f in meters}
            rows, n_vals = [], 0
            for g in groups:
                verb, tags, ts, rest = g[0], g[1], g[2], list(g[3:])
                vals = []
                for low, real in data:
                    if low in text:
                        vals.append(rest.pop(0))
                        continue
                    avg, mx = rest.pop(0), rest.pop(0)
                    v = mx if (verb, low) in meter_cols else avg
                    vals.append(None if v is None else float(v))
                n_vals += sum(v is not None for v in vals)
                rows.append((self._p(float(ts)), verb, self._tags(tags), *vals))
            names = ["zeit", "verbindung", "tags", *[real for _, real in data]]
            self._replace(c, cur, t, where, rng, names, rows)
            return n, len(rows)
        except Exception:
            c.rollback()
            raise
        finally:
            cur.close()

    def _replace(self, c, cur, t, where, rng, names, rows):
        """Abschnitt in einer Transaktion löschen und verdichtet neu schreiben. MSSQL per Bulk Copy (wie beim
        normalen Schreiben; executemany schafft dort ~300 Zeilen/s und hielte die Sperren minutenlang). Scheitert
        Bulk Copy, wird alles zurückgerollt und der Abschnitt per INSERT geschrieben."""
        from .targets import SqlTarget, _BcpFailed
        for bcp in ((True, False) if getattr(self.t, "_bcp", None) is not None else (False,)):
            cur.execute(f"DELETE FROM {self.t.q(t)} {where}", rng)
            try:
                if bcp:
                    self.t._insert(cur, t, names, rows)
                else:
                    SqlTarget._insert(self.t, cur, t, names, rows)
            except _BcpFailed as e:
                c.rollback()
                log.info("Verdichtung %s: Bulk Copy nicht möglich (%s), schreibe per INSERT", t, e)
                self.t._prepare_session(cur)
                continue
            c.commit()
            return

    @staticmethod
    def _tags(v):
        """Tags als Text; PostgreSQL liefert JSONB schon als Objekt."""
        if v is None or isinstance(v, str):
            return v
        return json.dumps(v, ensure_ascii=False)

    def purge(self, unit, before):
        c, cur = self._cur()
        try:
            cur.execute(f"DELETE FROM {self.t.q(unit)} WHERE zeit < {self.t.paramstyle}", (self._p(before),))
            n = cur.rowcount
            c.commit()
            return max(0, n or 0)
        except Exception:
            c.rollback()
            raise
        finally:
            cur.close()

    def preview(self, cutoffs: dict) -> list[dict]:
        """Anzahl betroffener Zeilen je Tabelle und Grenze, ohne etwas zu ändern."""
        out = []
        for u in self.units():
            c, cur = self._cur()
            try:
                cur.execute(f"SELECT MIN(zeit), COUNT(*) FROM {self.t.q(u)}")
                mn, total = cur.fetchone()
                items = []
                for label, ts in cutoffs.items():
                    self.t.check_deadline()
                    cur.execute(f"SELECT COUNT(*) FROM {self.t.q(u)} WHERE zeit < {self.t.paramstyle}", (self._p(ts),))
                    items.append({"what": label, "before": ts, "values": int(cur.fetchone()[0] or 0)})
                out.append({"unit": u, "oldest": self._epoch(mn), "rows": int(total or 0), "items": items})
            finally:
                cur.close()
                c.rollback()
        return out


def backend(t: dict, deadline: float | None = None):
    """Passende Umsetzung für den Datenbanktyp. deadline: Gesamtfrist der Vorschau, die Verdichtung läuft ohne."""
    from .targets import TARGET_TYPES, InfluxTarget
    tgt = TARGET_TYPES[t["type"]](t["params"])
    tgt.deadline = deadline
    if not tgt.supports_retention:   # InfluxDB 3 kann einzelne Werte nicht löschen
        raise RetentionError("Verdichtung ist mit diesem Datenbanktyp nicht möglich")
    if hasattr(tgt, "retention_backend"):   # interne Datenbank (app/internal_db.py)
        return tgt.retention_backend(t["id"])
    return InfluxBackend(tgt, t["id"]) if isinstance(tgt, InfluxTarget) else SqlBackend(tgt, t["id"])


# =================================================================== Ablauf
def preview(t: dict, deadline: float | None = None) -> dict:
    c = cfg(t["params"])
    if not c["enabled"]:
        raise RetentionError("Aufbewahrung ist bei diesem Ziel nicht eingeschaltet (erst speichern)")
    now = time.time()
    cut = {}
    for age, iv in stages(c)[::-1]:
        label = "Verdichten auf " + ("1 h" if iv == 3600 else next(k for k, v in INTERVALS.items() if v == iv))
        cut[label] = _floor(now - age * 86400, CHUNK_S)
    if c["delete_days"]:
        cut["Löschen"] = now - c["delete_days"] * 86400
    b = backend(t, deadline)
    try:
        units = b.preview(cut)
    finally:
        b.close()
    return {"fingerprint": fingerprint(t), "cfg": c, "units": units}


def run(t: dict, budget_s: float = BUDGET_S, stop: threading.Event | None = None) -> dict:
    """Ein Lauf für ein Ziel. Gibt den Zustand zurück (auch gespeichert)."""
    global _running
    tid = t["id"]
    st = state(tid)
    st.setdefault("wm", {})
    now = time.time()
    st["last_run"] = now
    if now - st.get("rescan", 0) > RESCAN_S:
        st["wm"], st["rescan"] = {}, now
    stats = {"chunks": 0, "before": 0, "after": 0, "purged": 0}
    c = cfg(t["params"])
    meters = _meters()
    b = None
    _running = tid
    try:
        b = backend(t)
        b.recover()
        backlog = False
        for age, iv in stages(c):
            cutoff = _floor(now - age * 86400, CHUNK_S)
            for unit in b.units():
                key = f"{unit}|{iv}"
                a = st["wm"].get(key)
                if a is None:
                    o = b.oldest(unit, cutoff)
                    a = cutoff if o is None else _floor(o, CHUNK_S)
                while a < cutoff:
                    if (stop is not None and stop.is_set()) or time.time() - now > budget_s:
                        backlog = True
                        break
                    r = b.compact(unit, a, a + CHUNK_S, iv, meters)
                    if r:
                        stats["chunks"] += 1
                        stats["before"] += r[0]
                        stats["after"] += r[1]
                    a += CHUNK_S
                    st["wm"][key] = a
                    _save_state(tid, st)
        if c["delete_days"] and not backlog:
            for unit in b.units():
                stats["purged"] += b.purge(unit, now - c["delete_days"] * 86400)
        tot = st.get("total") or {}
        st["total"] = {k: tot.get(k, 0) + stats[k] for k in stats}
        st.update(last=stats, backlog=backlog, error=None, last_ok=time.time())
        if stats["chunks"] or stats["purged"]:
            log.info("Verdichtung %s: %d Abschnitte, %d Werte -> %d, %d gelöscht%s", t["name"], stats["chunks"],
                     stats["before"], stats["after"], stats["purged"], " (Rest folgt)" if backlog else "")
    except Exception as e:
        msg = diag.redact(f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}")[:400]
        for k in ("token", "password"):   # Geheimnisse nie in Meldungen
            sec = str(t["params"].get(k) or "")
            if len(sec) >= 4:
                msg = msg.replace(sec, "***")
        if st.get("error") != msg:
            log.warning("Verdichtung %s: %s", t["name"], msg)
        st.update(error=msg, last=stats)
    finally:
        _running = None
        if b is not None:
            b.close()
        _save_state(tid, st)
    return st


# ============================================================ Hintergrund
_thread: threading.Thread | None = None
_stop = threading.Event()
_wake = threading.Event()
_force: set[int] = set()
_running: int | None = None


def wake(tid: int | None = None):
    """Lauf sofort anstoßen, mit tid für ein bestimmtes Ziel auch ohne Fälligkeit."""
    if tid is not None:
        _force.add(int(tid))
    _wake.set()


def _due(t, now) -> bool:
    """Ist das Ziel dran? Bei Rückstand oder Fehler früher als im normalen Abstand."""
    if not t.get("enabled"):
        return False
    try:
        if not cfg(t["params"])["enabled"] or not confirmed(t):
            return False
    except RetentionError:
        return False
    from . import migrate
    if migrate.busy(t["id"]):   # Übernahme alter Werte: erst danach verdichten
        return False
    if t["id"] in _force:
        return True
    st = state(t["id"])
    if st.get("backlog") or st.get("error"):
        return now - st.get("last_run", 0) >= TICK_S - 5
    return now - st.get("last_run", 0) >= RUN_EVERY_S


def _loop():
    """Thread: prüft regelmäßig alle Ziele und verdichtet nacheinander, nie zwei gleichzeitig."""
    _wake.wait(START_DELAY_S)
    while not _stop.is_set():
        _wake.clear()
        now = time.time()
        for t in store.list_targets():
            if _stop.is_set():
                break
            try:
                if _due(t, now):
                    _force.discard(t["id"])
                    run(t, stop=_stop)
            except Exception as e:   # z. B. Konfig-DB gesperrt
                log.debug("Verdichtung: %s", e)
        _wake.wait(TICK_S)


def start():
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="retention", daemon=True)
    _thread.start()


def stop():
    _stop.set()
    _wake.set()
