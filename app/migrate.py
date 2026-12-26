"""Alte Werte aus einer InfluxDB 2.x in eine SQL-Datenbank übernehmen, z. B. beim Umstieg auf TimescaleDB.

Läuft im Hintergrund, während der Collector normal weiterschreibt. Die Quelle wird nur gelesen. Übernommen wird, was
der Collector geschrieben hat (Werte mit Tag connection), auch von inzwischen gelöschten oder umbenannten Variablen.
Fremde Daten im selben Bucket bleiben außen vor.

Keine doppelten Werte, auch nach Abbruch, Neustart oder zweitem Lauf:
* Der Zeitraum wird abschnittsweise kopiert, älteste Werte zuerst. Vor dem Schreiben eines Abschnitts liest der
  Collector, welche Werte (Zeit, Measurement, Verbindung, Feld, Tags) im Ziel schon stehen, und lässt sie aus.
* Fertige Abschnitte merkt er sich und fängt beim nächsten Lauf dahinter an. Das ist nötig, falls eine der
  Datenbanken ihre Werte inzwischen verdichtet hat: Rohwerte kämen sonst zu den Mittelwerten dazu.
* Die Verdichtung (app/retention.py) beider Datenbanken ruht während der Übernahme.

Keine fehlenden Werte: InfluxDB zählt jeden Abschnitt zuerst. Kommen weniger Werte an als gezählt, gilt der Abschnitt
als gescheitert und wird wiederholt.
"""
from __future__ import annotations

import codecs
import csv
import datetime as dt
import hashlib
import json
import logging
import threading
import time

from . import diag, store
from .retention import LOCATION_KEYS, SELFTEST

log = logging.getLogger(__name__)

KEY = "migration"            # Einstellung mit dem laufenden bzw. letzten Auftrag
MARKS = "migration_marks"    # Einstellung: {Quelle+Ziel: {"from", "until"}} = fertig übernommener Zeitraum
DAY = 86400
MIN_STEP = 60                # kleinster Abschnitt (s)
MAX_ROWS = 150_000           # so viele Werte je Abschnitt (Arbeitsspeicher)
BATCH = 20_000               # Werte je Schreibvorgang
MARGIN_S = 60                # jüngste Werte auslassen: Sie stehen evtl. noch im Speicherpuffer des Ziels
OVERLAP_S = 3600             # der nächste Lauf prüft die letzte Stunde noch einmal (verspätet geschriebene Werte)
RETRIES = 8                  # Versuche je Abschnitt, dann bricht der Auftrag mit Fehler ab
RETRY_WAIT_S = 5             # Wartezeit nach dem ersten Fehlversuch, verdoppelt sich
RETRY_WAIT_MAX_S = 300
TIMEOUT_S = 120              # je Anfrage an InfluxDB ohne Daten
EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
MS = dt.timedelta(milliseconds=1)

_lock = threading.Lock()
_thread: threading.Thread | None = None
_stop = threading.Event()        # Abbruch durch den Benutzer oder Programmende
_shutdown = False                # Programmende: Auftrag bleibt „running“ und läuft nach dem Start weiter


class MigrationError(Exception):
    """Übernahme nicht möglich; der Text wird angezeigt."""


# =================================================================== Quelle
class Source:
    """Liest den Bucket über /api/v2/query als CSV. Der offizielle Client baut je Wert ein Objekt und ist dafür zu
    langsam."""

    def __init__(self, params: dict):
        import requests
        self.p = params
        self.s = requests.Session()
        self.s.trust_env = False   # wie der InfluxDB-Client: kein Proxy aus der Umgebung

    def close(self):
        self.s.close()

    def _base(self, a: float, b: float) -> str:
        from .targets import InfluxTarget
        return (f"from(bucket: {InfluxTarget._fs(self.p['bucket'].strip())})\n"
                f"  |> range(start: {int(a)}, stop: {int(b)})\n"
                f'  |> filter(fn: (r) => exists r.connection and r._measurement != "{SELFTEST}")\n')

    def query(self, flux: str):
        """Zeilen als (Datentypen, Spaltenname -> Position, Zeile). InfluxDB meldet Fehler mitten in der Antwort als
        eigene Tabelle mit der Spalte error; sie zu übersehen hieße, Werte zu verlieren."""
        with self.s.post((self.p.get("url") or "").strip().rstrip("/") + "/api/v2/query",
                         params={"org": (self.p.get("org") or "").strip()}, timeout=(10, TIMEOUT_S), stream=True,
                         allow_redirects=False,
                         headers={"Authorization": f"Token {(self.p.get('token') or '').strip()}", "Accept-Encoding": "gzip"},
                         json={"query": flux, "type": "flux",
                               "dialect": {"header": True, "delimiter": ",", "annotations": ["datatype"]}}) as r:
            if r.status_code != 200:
                try:
                    msg = r.json().get("message")
                except ValueError:
                    msg = None
                raise RuntimeError(f"InfluxDB ({r.status_code}): {msg or r.reason}"[:400])
            types: list[str] = []
            cols: dict[str, int] | None = None
            for row in csv.reader(self._lines(r)):
                if not row:   # Leerzeile: danach folgt eine Tabelle mit neuem Kopf
                    cols = None
                elif row[0] == "#datatype":
                    types, cols = row, None
                elif cols is None:
                    cols = {n: i for i, n in enumerate(row) if n}
                elif "error" in cols and "_value" not in cols:
                    raise RuntimeError(f"InfluxDB: {row[cols['error']]}"[:400])
                else:
                    yield types, cols, row

    @staticmethod
    def _lines(r):
        """Antwort in Zeilen zerlegen, Zeilenenden bleiben erhalten: In Textwerten dürfen welche vorkommen."""
        dec = codecs.getincrementaldecoder("utf-8")("replace")
        rest = ""
        for block in r.iter_content(1 << 16):
            *lines, rest = (rest + dec.decode(block)).split("\n")
            for x in lines:
                yield x + "\n"
        rest += dec.decode(b"", True)
        if rest:
            yield rest

    def series(self, a: float, b: float) -> list[dict]:
        """Je Measurement und Verbindung: Anzahl Werte, erster und letzter Zeitpunkt."""
        out: dict[tuple, dict] = {}
        for what in ("count", "first", "last"):
            keep = '"_measurement", "connection", ' + ('"_value"' if what == "count" else '"_time"')
            q = self._base(a, b) + f"  |> {what}()\n  |> keep(columns: [{keep}])\n" \
                '  |> group(columns: ["_measurement", "connection"])\n'
            q += {"count": "  |> sum()", "first": '  |> min(column: "_time")', "last": '  |> max(column: "_time")'}[what]
            for _, c, row in self.query(q):
                d = out.setdefault((row[c["_measurement"]], row[c["connection"]]), {"values": 0, "first": None, "last": None})
                if what == "count":
                    d["values"] += int(row[c["_value"]])
                else:
                    t = _ms(row[c["_time"]]) / 1000
                    d[what] = t if d[what] is None else (min if what == "first" else max)(d[what], t)
        return [{"measurement": m, "connection": cn, **d} for (m, cn), d in sorted(out.items())]

    def count(self, a: float, b: float) -> int:
        """Anzahl Werte im Abschnitt; rechnet InfluxDB in der Speicher-Engine."""
        q = self._base(a, b) + '  |> count()\n  |> keep(columns: ["_value"])\n  |> group()\n  |> sum()'
        return sum(int(row[c["_value"]]) for _, c, row in self.query(q))

    def values(self, a: float, b: float):
        """Einzelwerte als (ts_ms, measurement, feld, wert, tags); tags als Tupel aus (Name, Wert)."""
        last, conv, tag_cols = None, None, []
        for types, c, row in self.query(self._base(a, b) + '  |> drop(columns: ["_start", "_stop"])'):
            if c is not last:   # neue Tabelle: Datentyp und Tag-Spalten bestimmen
                last = c
                conv = _CONV.get(types[c["_value"]], _text)
                tag_cols = [(n, i) for n, i in c.items() if not n.startswith("_") and n not in ("result", "table")]
                it, im, jf, iv = c["_time"], c["_measurement"], c["_field"], c["_value"]
            yield _ms(row[it]), row[im], row[jf], conv(row[iv]), tuple((n, row[i]) for n, i in tag_cols if row[i] != "")


_CONV = {"double": float, "long": int, "unsignedLong": int, "boolean": lambda s: s == "true"}


def _text(s: str) -> str:
    """InfluxDB macht im CSV aus jedem Zeilenumbruch in einem Text CR+LF."""
    return s.replace("\r\n", "\n")


def _ms(s: str) -> int:
    """RFC 3339 -> ms seit 1970, ganzzahlig gerechnet."""
    return (dt.datetime.fromisoformat(s) - EPOCH) // MS


# ===================================================================== Ziel
def _tags_key(v) -> str:
    """Tags unabhängig von Schreibweise und Reihenfolge vergleichbar machen (JSONB sortiert um)."""
    if not v:
        return ""
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return v
    return json.dumps(v, sort_keys=True, ensure_ascii=False) if v else ""


def _existing(tgt, t: str, a: float, b: float) -> set[tuple]:
    """Schlüssel aller Werte, die in Tabelle t in diesem Abschnitt schon stehen."""
    ph, out, cache = tgt.paramstyle, set(), {}
    tgt._ensure_table(t)
    c = tgt._conn()
    cur = c.cursor()
    try:
        tgt._prepare_session(cur)
        cur.execute(f"SELECT zeit, measurement, verbindung, feld, tags FROM {tgt.q(t)} "
                    f"WHERE zeit >= {ph} AND zeit < {ph}", (tgt._ts(a * 1000), tgt._ts(b * 1000)))
        while rows := cur.fetchmany(20_000):
            for z, m, v, f, tags in rows:
                raw = tags if isinstance(tags, str) or tags is None else json.dumps(tags, ensure_ascii=False)
                k = cache.get(raw)
                if k is None:
                    k = cache[raw] = _tags_key(raw)
                out.add((tgt._ms(z), m, v, f, k))
    finally:
        cur.close()
        c.rollback()
    return out


class _Units:
    """Einheit je Verbindung und Variable aus der heutigen Konfiguration. InfluxDB kennt sie nur, wenn der Tag unit
    eingeschaltet war."""

    def __init__(self):
        self.units, self.own = {}, set()
        for c in store.list_connections():
            for v in store.list_variables(c["id"]):
                u = v.get("unit") or ((v.get("meter") or {}).get("unit") if (v.get("meter") or {}).get("kind") else "")
                if u:
                    self.units[(c["name"], v["name"])] = u
                if "unit" in {**(c.get("tags") or {}), **(v.get("tags") or {})}:
                    self.own.add(c["name"])   # eigener Tag „unit“, gehört nicht dem Collector

    def split(self, tags: dict, field: str) -> str:
        """Einheit bestimmen und den Tag unit entfernen; im Ziel steht sie in der Spalte einheit."""
        conn = tags.get("connection", "")
        u = tags.pop("unit", "") if conn not in self.own else ""
        return u or self.units.get((conn, field), "")


# ================================================================== Auftrag
def _sig(t: dict) -> str:
    """Kennung des Speicherorts. Zeigt eine Datenbank inzwischen woanders hin, gilt der alte Stand nicht mehr."""
    loc = {k: str(t["params"].get(k) or "").strip() for k in LOCATION_KEYS}
    return hashlib.sha256(json.dumps([t["type"], loc], sort_keys=True).encode()).hexdigest()[:16]


def _pair(source: int, target: int) -> tuple[dict, dict]:
    """Beide Datenbanken laden und prüfen, ob die Übernahme zwischen ihnen geht."""
    from .targets import TARGET_TYPES, InfluxTarget, SqlTarget
    src, dst = store.get_target(source), store.get_target(target)
    if not src or not dst:
        raise MigrationError("Datenbank nicht gefunden")
    if not issubclass(TARGET_TYPES.get(src["type"], object), InfluxTarget):
        raise MigrationError("Übernehmen geht nur aus einer InfluxDB 2.x")
    cls = TARGET_TYPES.get(dst["type"], object)
    if not issubclass(cls, SqlTarget):
        raise MigrationError("Übernehmen geht nur nach PostgreSQL, TimescaleDB, MariaDB/MySQL oder SQL Server")
    if cls(dst["params"]).wide:
        raise MigrationError("Übernehmen geht nur in Datenbanken mit dem Zeilenformat")
    return src, dst


def state() -> dict:
    """Laufender bzw. letzter Auftrag; status: none, running, stopped, done, error."""
    st = store.get_setting(KEY, None)
    if not st:
        return {"status": "none"}
    span = st["end"] - st["start"]
    pct = 100.0 if st["status"] == "done" else round(100 * (st["pos"] - st["start"]) / span, 1) if span > 0 else 0.0
    out = {k: v for k, v in st.items() if k not in ("sig",)}
    for k in ("source", "target"):
        t = store.get_target(st[k])
        out[k + "_name"] = t["name"] if t else None
    return {**out, "pct": pct, "stopping": st["status"] == "running" and _stop.is_set()}


def busy(tid: int) -> bool:
    """Ist die Datenbank an einer laufenden Übernahme beteiligt? Dann ruht ihre Verdichtung."""
    if not (_thread and _thread.is_alive()):
        return False
    st = store.get_setting(KEY, None) or {}
    return st.get("status") == "running" and tid in (st.get("source"), st.get("target"))


def _start_time(dst: dict, since: float | None) -> float:
    """Frühester Zeitpunkt: Wunsch des Benutzers, aber nichts, was die Aufbewahrung des Ziels gleich löschen würde."""
    from . import retention
    a = max(0.0, float(since or 0))
    c = retention.cfg(dst["params"])
    if c["enabled"] and c["delete_days"]:
        a = max(a, time.time() - c["delete_days"] * DAY)
    return a


def preview(source: int, target: int, since: float | None = None) -> dict:
    """Was übernommen würde. Liest nur."""
    src, dst = _pair(source, target)
    a = _start_time(dst, since)
    s = Source(src["params"])
    try:
        items = s.series(a, time.time())
    finally:
        s.close()
    mark = (store.get_setting(MARKS, None) or {}).get(f"{_sig(src)}>{_sig(dst)}")
    return {"series": items, "values": sum(i["values"] for i in items),
            "first": min((i["first"] for i in items if i["first"]), default=None),
            "last": max((i["last"] for i in items if i["last"]), default=None),
            "done_until": mark["until"] if mark and mark["from"] <= a else None}


def start(source: int, target: int, since: float | None = None, full: bool = False) -> dict:
    """Übernahme beginnen oder fortsetzen. full = auch schon fertige Abschnitte noch einmal vergleichen."""
    from . import retention
    from .targets import targets
    src, dst = _pair(source, target)
    with _lock:
        if _thread and _thread.is_alive():
            raise MigrationError("Es läuft schon eine Übernahme")
        if retention._running in (src["id"], dst["id"]):
            raise MigrationError("Gerade läuft die Verdichtung einer der beiden Datenbanken, bitte in ein paar Minuten erneut starten")
        # Werte aus dem Festplatten-Puffer landen erst später im Ziel. Die Übernahme sähe sie dort nicht und
        # schriebe sie ein zweites Mal.
        w = targets.workers.get(dst["id"])
        if w is not None and (w.fail_since or (w.disk is not None and len(w.disk))):
            raise MigrationError("Die Zieldatenbank schreibt gerade nicht oder arbeitet noch ihren Puffer ab, bitte danach erneut starten")
        sig = f"{_sig(src)}>{_sig(dst)}"
        a = _start_time(dst, since)
        mark = (store.get_setting(MARKS, None) or {}).get(sig)
        begin = a
        if mark and mark["from"] <= a and not full:
            begin = max(a, mark["until"] - OVERLAP_S)
        end = float(int(time.time() - MARGIN_S))
        store.set_setting(KEY, {"status": "running", "source": src["id"], "target": dst["id"], "sig": sig, "since": a,
                                "start": min(begin, end), "end": end, "pos": min(begin, end), "located": False,
                                "read": 0, "written": 0, "existing": 0, "rejected": 0, "error": None, "warning": None,
                                "started": time.time(), "finished": None})
        _launch()
    return state()


def stop_job() -> dict:
    """Vom Benutzer angehalten; ein neuer Start macht an derselben Stelle weiter."""
    _stop.set()
    t = _thread
    if t and t.is_alive():
        t.join(5)
    return state()


def _launch():
    global _thread
    _stop.clear()
    _thread = threading.Thread(target=_run, name="migration", daemon=True)
    _thread.start()


def start_service():
    """Beim Programmstart: einen unterbrochenen Auftrag fortsetzen."""
    global _shutdown
    _shutdown = False
    if (store.get_setting(KEY, None) or {}).get("status") == "running":
        log.info("Übernahme alter Werte wird fortgesetzt")
        with _lock:
            _launch()


def stop_service():
    """Beim Beenden: Der Auftrag bleibt offen. Kurz warten, damit der laufende Schreibvorgang noch fertig wird."""
    global _shutdown
    _shutdown = True
    _stop.set()
    if _thread and _thread.is_alive():
        _thread.join(10)


def _mark(st: dict):
    """Fertigen Zeitraum merken. Lückenlos ist er nur, wenn der Auftrag am bisherigen Stand anschließt."""
    marks = store.get_setting(MARKS, None) or {}
    m = marks.get(st["sig"])
    if m and st["start"] <= m["until"] and st["pos"] >= m["from"]:
        m = {"from": min(m["from"], st["since"]), "until": max(m["until"], st["pos"])}
    else:
        m = {"from": st["since"], "until": st["pos"]}
    store.set_setting(MARKS, {**marks, st["sig"]: m})


def _err(e: Exception, *cfgs) -> str:
    """Fehlertext ohne Zugangsdaten."""
    msg = str(e).splitlines()[0] if str(e) else ""
    msg = diag.redact(msg if isinstance(e, MigrationError) else f"{type(e).__name__}: {msg}")
    for t in cfgs:
        for k in ("token", "password"):
            sec = str(((t or {}).get("params") or {}).get(k) or "")
            if len(sec) >= 4:
                msg = msg.replace(sec, "***")
    return msg[:400]


def _run():
    """Thread: Abschnitt für Abschnitt kopieren, Stand nach jedem Abschnitt speichern."""
    from .targets import TARGET_TYPES
    st = store.get_setting(KEY)
    src = dst = tgt = source = None
    tries, step = 0, DAY
    try:
        while True:
            if _stop.is_set():
                if not _shutdown:
                    st.update(status="stopped", finished=time.time())
                break
            try:
                # Bei jedem Abschnitt neu prüfen: Die Datenbank kann inzwischen geändert oder gelöscht sein
                s2, d2 = _pair(st["source"], st["target"])
                if f"{_sig(s2)}>{_sig(d2)}" != st["sig"]:
                    raise MigrationError("Die Einstellungen einer der beiden Datenbanken wurden geändert, bitte neu starten")
                if tgt is None or s2["params"] != src["params"] or d2["params"] != dst["params"]:
                    for x in (source, tgt):
                        if x is not None:
                            x.close()
                    src, dst = s2, d2
                    source, tgt, units = Source(src["params"]), TARGET_TYPES[dst["type"]](dst["params"]), _Units()
                if not st["located"]:
                    # Anfang suchen, damit nicht jeder leere Tag seit 1970 einzeln abgefragt wird
                    firsts = [i["first"] for i in source.series(st["start"], st["end"]) if i["first"]]
                    st["start"] = st["pos"] = float(int(min(firsts))) if firsts else st["end"]
                    st["located"] = True
                    store.set_setting(KEY, st)
                if st["pos"] >= st["end"]:
                    st.update(status="done", finished=time.time(), error=None)
                    break
                a, b = st["pos"], min(st["pos"] + step, st["end"])
                n = source.count(a, b)
                if n > MAX_ROWS and step > MIN_STEP:
                    step = max(MIN_STEP, int(min(step, b - a) * MAX_ROWS / n * 0.8))
                    continue
                r = _copy(source, tgt, units, a, b, n) if n else {}
                if r is None:   # angehalten; der angefangene Abschnitt wird beim nächsten Mal abgeglichen
                    continue
                for k, x in r.items():
                    if k == "why":
                        st["warning"] = x or st["warning"]
                    else:
                        st[k] += x
                st.update(pos=b, error=None)
                tries = 0
                store.set_setting(KEY, st)
                _mark(st)
                if n < MAX_ROWS // 3:
                    step = min(DAY, step * 2)
            except MigrationError:
                raise
            except Exception as e:  # noqa: BLE001 - z. B. Datenbank kurz weg: später noch einmal
                tries += 1
                msg = _err(e, src, dst)
                log.warning("Übernahme alter Werte, Versuch %d von %d: %s", tries, RETRIES, msg)
                if tgt is not None:
                    tgt.close()
                if tries >= RETRIES:
                    raise
                st["error"] = msg
                store.set_setting(KEY, st)
                _stop.wait(min(RETRY_WAIT_MAX_S, RETRY_WAIT_S * 2 ** (tries - 1)))
    except Exception as e:  # noqa: BLE001
        st.update(status="error", error=_err(e, src, dst), finished=time.time())
        log.error("Übernahme alter Werte abgebrochen: %s", st["error"])
    finally:
        for x in (source, tgt):
            if x is not None:
                x.close()
        store.set_setting(KEY, st)
    if st["status"] == "done":
        log.info("Übernahme alter Werte fertig: %d gelesen, %d geschrieben, %d schon vorhanden, %d abgelehnt",
                 st["read"], st["written"], st["existing"], st["rejected"])
    if st["status"] != "running":
        _after(st)


def _after(st: dict):
    """Verdichtung und Größenmessung des Ziels auf die neuen alten Werte einstellen."""
    from . import retention, usage
    try:
        if st["written"]:
            rs = retention.state(st["target"])
            rs["wm"] = {}   # ganzer Zeitraum erneut prüfen, sonst blieben die übernommenen Rohwerte liegen
            retention._save_state(st["target"], rs)
            usage.forget(st["target"])   # der Sprung ist kein tägliches Wachstum
            usage.refresh(st["target"])
    except Exception as e:  # noqa: BLE001 - die Werte sind übernommen
        log.warning("Übernahme alter Werte, Abschluss: %s", _err(e))


def _copy(source: Source, tgt, units: _Units, a: float, b: float, expected: int) -> dict | None:
    """Einen Abschnitt übernehmen. None = angehalten."""
    from .targets import _tags_json
    new, read = [], 0
    have: dict[str, set] = {}     # Tabelle -> schon vorhandene Werte
    series: dict[tuple, tuple] = {}   # was für alle Werte einer Reihe gleich ist, nur einmal bestimmen
    for ts, meas, field, val, raw_tags in source.values(a, b):
        read += 1
        sk = (meas, field, raw_tags)
        hit = series.get(sk)
        if hit is None:
            tags = dict(raw_tags)
            unit = units.split(tags, field)
            table = tgt.table_for(meas)
            if table not in have:
                have[table] = _existing(tgt, table, a, b)
            rest = {k: v for k, v in tags.items() if k != "connection"}
            hit = series[sk] = (tags, unit, have[table], (
                tgt._cut(meas, 200), tgt._cut(tags.get("connection", ""), 200), tgt._cut(field, 200),
                _tags_key(_tags_json(rest))))
        tags, unit, seen, rest_key = hit
        key = (ts, *rest_key)
        if key in seen:
            continue
        seen.add(key)
        new.append({"measurement": meas, "tags": tags, "fields": {field: val}, "ts_ms": ts, "unit": unit})
    if read < expected:
        raise RuntimeError(f"InfluxDB hat nur {read} von {expected} Werten geliefert")
    rejected, why = 0, None
    for i in range(0, len(new), BATCH):
        if _stop.is_set():
            return None
        t0 = time.monotonic()
        tgt.write(new[i:i + BATCH])
        n, w = tgt.take_rejected()
        rejected, why = rejected + n, w or why
        _stop.wait(min(1.0, (time.monotonic() - t0) * 0.2))   # Lesezyklen und laufendes Schreiben gehen vor
    after = getattr(tgt, "after_import", None)
    if after:
        after(sorted(have), b)
    return {"read": read, "existing": read - len(new), "written": len(new) - rejected, "rejected": rejected,
            "why": why}
