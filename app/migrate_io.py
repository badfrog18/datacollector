"""Lesen und Schreiben je Datenbanktyp für die Übernahme von Werten (app/migrate.py).

Jede Datenbank legt Werte anders ab: eine Zeile je Wert, eine Spalte je Variable, Line Protocol oder SQLite-Reihen. Die
Klassen hier liefern sie einheitlich als Tupel
    (ts_ms, measurement, verbindung, feld, wert, tags, einheit)
mit tags = sortiertes Tupel aus (Name, Wert) ohne connection. Dieselbe Klasse dient als Quelle und als Ziel: Was im Ziel
schon steht, wird genauso gelesen wie eine Quelle und über key() verglichen.

Quellen werden nur gelesen, es werden auch keine Tabellen oder Dateien angelegt.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import re
import time

from . import store
from .retention import SELFTEST
from .targets import SPLIT_ONE, TARGET_TYPES, DataRejected, InfluxTarget, PostgresTarget, SqlTarget

TIMEOUT_S = 120              # je Anfrage ohne Daten
DAY = 86400
SPAN_S = 7 * DAY             # Zählen in SQL-Datenbanken in Abschnitten: Ihre Verbindungen brechen nach 30 s ab
EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
MS = dt.timedelta(milliseconds=1)
FETCH = 20_000
SQL_READ_S = 600             # Höchstdauer einer SQL-Abfrage, wo die Verbindung keine eigene Grenze hat (PostgreSQL)
QUERY_S = 1800               # Höchstdauer einer InfluxDB-Antwort insgesamt
ROW_MAX = 4 * 1048576        # Bytes je Datensatz bei InfluxDB 2 (ein Wert) …
ROW3_MAX = 32 * 1048576      # … und bei InfluxDB 3 (alle Spalten eines Zeitpunkts)
ERROR_MAX = 65536            # so viel wird von einer Fehlerantwort gelesen
SERIES_MAX = 100_000         # Reihen in der Übersicht
#: Namen, wie sie der Collector anlegt (sql_name). Andere Tabellen und Spalten im Schema gehören ihm nicht
_OWN_NAME = re.compile(r"[a-z0-9_]{1,63}")


class Names:
    """Was nur die Konfiguration weiß: Einheiten, eigene Tags „unit“, Measurements und Ja/Nein-Variablen."""

    def __init__(self):
        self.units: dict[tuple, str] = {}
        self.own_unit: set[str] = set()       # Verbindungen mit eigenem Tag „unit“, der nicht vom Collector kommt
        self.bools: set[tuple] = set()
        self.meas: dict[str, str] = {}        # Verbindung -> Measurement
        self.vars: dict[str, dict[str, str]] = {}   # Verbindung -> {Variable: Measurement}
        for c in store.list_connections():
            cm = self.meas[c["name"]] = c.get("measurement") or c["name"]
            vs = self.vars[c["name"]] = {}
            for v in store.list_variables(c["id"]):
                vs[v["name"]] = v.get("measurement") or cm
                u = v.get("unit") or ((v.get("meter") or {}).get("unit") if (v.get("meter") or {}).get("kind") else "")
                if u:
                    self.units[(c["name"], v["name"])] = u
                if "unit" in {**(c.get("tags") or {}), **(v.get("tags") or {})}:
                    self.own_unit.add(c["name"])
        self._live()

    def _live(self):
        """SQL-Datenbanken speichern Ja/Nein als 1/0. InfluxDB legt den Typ eines Feldes aber fest: Kämen die alten
        Werte als Zahl, lehnte sie danach die laufenden Ja/Nein-Werte ab. Den Typ verrät der aktuelle Wert."""
        from .collector import manager
        for w in list(manager.workers.values()):
            for v in store.list_variables(w.cid):
                if isinstance((w.values.get(v["id"]) or {}).get("value"), bool):
                    self.bools.add((w.conn["name"], v["name"]))


def _ms(s: str) -> int:
    """RFC 3339 -> ms seit 1970, ganzzahlig gerechnet."""
    return (dt.datetime.fromisoformat(s) - EPOCH) // MS


class Io:
    """Gemeinsamer Teil. key_unit: Der Tag „unit“ in dieser Datenbank kann die Einheit des Collectors sein."""
    batch = 20_000               # Werte je Schreibvorgang
    merge = False                # Werte desselben Zeitpunkts in einen Datensatz zusammenfassen

    def __init__(self, cfg: dict, names: Names):
        self.cfg, self.names = cfg, names
        self.tgt = TARGET_TYPES[cfg["type"]](cfg["params"])

    def close(self):
        self.tgt.close()

    # --- Lesen; Zeiten in Unix-Sekunden, a einschließlich, b ausschließlich
    def first(self, a: float, b: float) -> float | None:
        """Zeitpunkt des ältesten Werts."""
        return min((s["first"] for s in self.series(a, b)), default=None)

    def series(self, a: float, b: float) -> list[dict]:
        """Je Measurement und Verbindung: Anzahl Werte, erster und letzter Zeitpunkt."""
        raise NotImplementedError

    def count(self, a: float, b: float) -> int:
        """Anzahl der Werte, die values() mindestens liefern muss."""
        raise NotImplementedError

    def values(self, a: float, b: float):
        raise NotImplementedError

    # --- Schreiben
    def names_as_stored(self, meas: str, conn: str, field: str) -> tuple:
        """Namen so, wie diese Datenbank sie ablegt (gekürzt, ersetzt)."""
        return meas, conn, field

    def tag_as_stored(self, s: str) -> str:
        return s

    def key(self, meas, conn, field, tags) -> tuple:
        """Kennung der Reihe im Ziel. Leere Tags zählen nicht, InfluxDB speichert sie nicht."""
        own = conn in self.names.own_unit
        return (*self.names_as_stored(meas, conn, field),
                tuple(sorted((self.tag_as_stored(k), self.tag_as_stored(v)) for k, v in tags
                             if v != "" and (own or k != "unit"))))

    def prepare(self, existing_types: dict):
        """Vor jedem Abschnitt: Datentypen im Ziel merken. existing_types = {(measurement, feld): Python-Typen}."""

    def kind(self, meas, conn, field) -> str | None:
        """Datentyp, den das Ziel für dieses Feld verlangt: num, int, bool, text; None = beliebig."""
        return None

    def write(self, records: list[dict]) -> tuple[int, str | None]:
        """Schreiben -> (abgelehnte Datensätze, Grund)."""
        self.tgt.write(records)
        return self.tgt.take_rejected()

    def after(self, until: float):
        """Nach einem fertigen Abschnitt."""

    def min_time(self) -> float:
        """Älteres würde das Ziel nicht annehmen oder gleich wieder löschen."""
        return 0.0

    def room(self) -> int | None:
        """So viele Bytes passen noch hinein, bevor das Ziel alte Werte löscht; None = keine Grenze."""
        return None


# =============================================================== InfluxDB 2.x
class Influx2Io(Io):
    """Liest den Bucket über /api/v2/query als CSV. Der offizielle Client baut je Wert ein Objekt und ist dafür zu
    langsam."""
    batch = 5000
    merge = True

    def __init__(self, cfg, names):
        super().__init__(cfg, names)
        import requests
        self.p = cfg["params"]
        self.s = requests.Session()
        self.s.trust_env = False   # wie der InfluxDB-Client: kein Proxy aus der Umgebung
        self._types: dict = {}

    def close(self):
        self.s.close()
        super().close()

    def _base(self, a: float, b: float) -> str:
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
                    msg = json.loads(_error_text(r)).get("message")
                except (ValueError, AttributeError):
                    msg = None
                raise RuntimeError(f"InfluxDB ({r.status_code}): {msg or r.reason}"[:400])
            types: list[str] = []
            cols: dict[str, int] | None = None
            lines = _Lines(r, ROW_MAX)
            for row in csv.reader(lines):
                lines.done()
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

    def series(self, a, b):
        out: dict[tuple, dict] = {}
        for what in ("count", "first", "last"):
            keep = '"_measurement", "connection", ' + ('"_value"' if what == "count" else '"_time"')
            q = self._base(a, b) + f"  |> {what}()\n  |> keep(columns: [{keep}])\n" \
                '  |> group(columns: ["_measurement", "connection"])\n'
            q += {"count": "  |> sum()", "first": '  |> min(column: "_time")', "last": '  |> max(column: "_time")'}[what]
            for _, c, row in self.query(q):
                k = row[c["_measurement"]], row[c["connection"]]
                if what == "count":
                    _add(out, k, int(row[c["_value"]]), None, None)
                else:
                    t = _ms(row[c["_time"]]) / 1000
                    _add(out, k, 0, t, t)
        return _series_list(out)

    def count(self, a, b):
        q = self._base(a, b) + '  |> count()\n  |> keep(columns: ["_value"])\n  |> group()\n  |> sum()'
        return sum(int(row[c["_value"]]) for _, c, row in self.query(q))

    def values(self, a, b):
        last = None
        for types, c, row in self.query(self._base(a, b) + '  |> drop(columns: ["_start", "_stop"])'):
            if c is not last:   # neue Tabelle: Datentyp und Tag-Spalten bestimmen
                last = c
                conv = _CONV.get(types[c["_value"]], _text)
                tag_cols = sorted((n, i) for n, i in c.items()
                                  if not n.startswith("_") and n not in ("result", "table", "connection"))
                it, im, ic, jf, iv = c["_time"], c["_measurement"], c["connection"], c["_field"], c["_value"]
            yield (_ms(row[it]), row[im], row[ic], row[jf], conv(row[iv]),
                   tuple((n, row[i]) for n, i in tag_cols if row[i] != ""), None)

    def prepare(self, existing_types):
        self._types = existing_types

    def kind(self, meas, conn, field):
        ts = self._types.get((meas, field)) or ()
        return next((k for t, k in ((bool, "bool"), (str, "text"), (int, "int"), (float, "num")) if t in ts), None)

    def write(self, records):
        """Lehnt InfluxDB Punkte ab (Typ passt nicht, älter als die Aufbewahrungsdauer), sind die übrigen desselben
        Stapels meist gespeichert. Feld für Feld wiederholt ist sicher, was fehlt; doppelt wird dabei nichts."""
        try:
            self.tgt.write(records)
            return 0, None
        except DataRejected as e:
            why = str(e)
        fields: dict[tuple, list[dict]] = {}
        for r in records:
            for f, v in r["fields"].items():
                fields.setdefault((r["measurement"], f), []).append({**r, "fields": {f: v}})
        lost = 0
        for recs in fields.values():
            try:
                self.tgt.write(recs)
            except DataRejected as e:
                why = str(e)
                m = re.search(r"dropped=(\d+)", why)
                lost += min(len(recs), int(m.group(1))) if m else len(recs)
        return lost, why

    def min_time(self):
        """Aufbewahrungsdauer des Buckets; darf der Token sie nicht lesen, entscheidet das Schreiben."""
        try:
            with self.tgt._client() as c:
                bs = c.buckets_api().find_buckets(name=self.p["bucket"].strip(), org=(self.p.get("org") or "").strip() or None).buckets
            keep = max((int(r.every_seconds or 0) for r in bs[0].retention_rules or []), default=0) if bs else 0
        except Exception:  # noqa: BLE001
            return 0.0
        return time.time() - keep + 3600 if keep else 0.0


class _Lines:
    """HTTP-Antwort in Zeilen zerlegen, Zeilenenden bleiben erhalten: In Textwerten dürfen welche vorkommen.

    Ein Datensatz darf limit Bytes haben, die ganze Antwort QUERY_S dauern. Eine Gegenstelle, die endlos sendet
    (falsche Adresse, fremder Server), füllte sonst den Speicher. Nach jedem Datensatz done() aufrufen."""

    def __init__(self, r, limit: int):
        self.raw, self.limit, self.size = r.raw, limit, 0
        self.until = time.monotonic() + QUERY_S

    def done(self):
        self.size = 0

    def _check(self, n: int):
        if n > self.limit:
            raise ValueError("Antwort von InfluxDB ist zu groß oder hat ein falsches Format")

    def __iter__(self):
        parts, n = [], 0   # Anfang einer Zeile, deren Ende noch fehlt
        # read1 liefert, was gerade da ist: So greift die Zeitgrenze auch, wenn die Gegenstelle tröpfelt
        while block := self.raw.read1(65536, decode_content=True):
            if time.monotonic() > self.until:
                raise TimeoutError("Zeitüberschreitung bei InfluxDB")
            if b"\n" not in block:
                parts.append(block)
                n += len(block)
                self._check(self.size + n)
                continue
            *lines, rest = b"".join([*parts, block]).split(b"\n")
            for x in lines:
                self.size += len(x) + 1
                self._check(self.size)
                yield x.decode("utf-8", "replace") + "\n"
            parts, n = [rest], len(rest)
        if n:
            yield b"".join(parts).decode("utf-8", "replace")


def _error_text(r) -> str:
    """Anfang einer Fehlerantwort, begrenzt in Menge und Zeit."""
    body, until = b"", time.monotonic() + 10
    while len(body) < ERROR_MAX and time.monotonic() < until and (block := r.raw.read1(ERROR_MAX, decode_content=True)):
        body += block
    return body.decode("utf-8", "replace")


_CONV = {"double": float, "long": int, "unsignedLong": int, "boolean": lambda s: s == "true"}


def _text(s: str) -> str:
    """InfluxDB macht im CSV aus jedem Zeilenumbruch in einem Text CR+LF."""
    return s.replace("\r\n", "\n")


def _add(out: dict, key: tuple, n: int, lo, hi):
    """Teilergebnis zur Übersicht je Measurement und Verbindung dazuzählen."""
    if key not in out and len(out) >= SERIES_MAX:
        raise ValueError("Die Datenbank liefert zu viele Reihen")
    d = out.setdefault(key, {"values": 0, "first": None, "last": None})
    d["values"] += n
    if lo is not None:
        d["first"] = lo if d["first"] is None else min(d["first"], lo)
        d["last"] = hi if d["last"] is None else max(d["last"], hi)


def _series_list(out: dict) -> list[dict]:
    return [{"measurement": m, "connection": c, **d} for (m, c), d in sorted(out.items()) if d["values"]]


# =============================================================== InfluxDB 3.x
#: Gelöschte Tabellen bleiben bis zum endgültigen Entfernen sichtbar, mit dem Löschzeitpunkt am Namen
_DELETED = re.compile(r"-\d{8}T\d{6}$")


class Influx3Io(Io):
    merge = True

    def __init__(self, cfg, names):
        super().__init__(cfg, names)
        self._cols: dict[str, dict[str, str]] | None = None

    def _tables(self) -> dict[str, dict[str, str]]:
        """{Tabelle: {Spalte: Typ}} aller Tabellen des Collectors, erkennbar am Tag connection."""
        rows = self.tgt._sql("SELECT table_name, column_name FROM information_schema.columns "
                             "WHERE table_schema = 'iox' AND column_name = 'connection'")
        out = {}
        for t in sorted(r["table_name"] for r in rows):
            if _DELETED.search(t):
                continue
            cols = self.tgt._columns(t, None)
            if t != SELFTEST and cols.get("connection") == "tag":
                out[t] = cols
        return out

    @staticmethod
    def _range(a, b) -> str:
        return f"time >= to_timestamp_millis({int(a * 1000)}) AND time < to_timestamp_millis({int(b * 1000)})"

    def first(self, a, b):
        """InfluxDB 3 Core lehnt Abfragen über lange Zeiträume ab. Das Alter der Dateien steht in einer Systemtabelle;
        davor können nur noch Werte liegen, die noch in keiner Datei stehen, und dafür gilt die Grenze nicht."""
        from .influx3 import _FileLimit, _ident
        found = []
        for t in self._tables():
            q = f"SELECT CAST(min(time) AS BIGINT) AS t FROM {_ident(t)} WHERE "
            try:
                lo = self.tgt._sql("SELECT min(min_time) AS t FROM system.parquet_files WHERE table_name = $t", {"t": t})
                file_s = int(lo[0]["t"]) / 1e9 if lo and lo[0].get("t") is not None else None
            except (RuntimeError, ValueError, TypeError):
                file_s = None
            end = b if file_s is None else min(b, max(a, file_s))
            if file_s is not None and file_s < b:
                found.append(max(a, file_s))
            try:
                if end > a:
                    found += [int(r["t"]) / 1e9 for r in self.tgt._sql(q + self._range(a, end)) if r.get("t") is not None]
            except _FileLimit:   # Systemtabelle nicht lesbar: in Abschnitten suchen
                def run(x, y):
                    if not hit:
                        hit.extend(int(r["t"]) / 1e9 for r in self.tgt._sql(q + self._range(x / 1000, (y + 1) / 1000))
                                   if r.get("t") is not None)
                hit: list[float] = []
                self.tgt._spans(int(a * 1000), int(end * 1000) - 1, run)
                found += hit
        return min(found, default=None)

    def series(self, a, b):
        from .influx3 import _ident
        out: dict[tuple, dict] = {}
        lo = self.first(a, b)
        if lo is None:
            return []
        for t, cols in self._tables().items():
            n = " + ".join(f"count({_ident(c)})" for c, k in cols.items() if k != "tag")

            def run(x, y):
                for r in self.tgt._sql(f"SELECT \"connection\" AS c, {n} AS n, CAST(min(time) AS BIGINT) AS lo, "
                                       f"CAST(max(time) AS BIGINT) AS hi FROM {_ident(t)} "
                                       f"WHERE {self._range(x / 1000, (y + 1) / 1000)} AND \"connection\" IS NOT NULL GROUP BY 1"):
                    _add(out, (t, r["c"]), int(r["n"]), int(r["lo"]) / 1e9, int(r["hi"]) / 1e9)
            if n:
                self.tgt._spans(int(lo * 1000), int(b * 1000) - 1, run)
        return _series_list(out)

    def count(self, a, b):
        from .influx3 import _ident
        total = 0
        for t, cols in self._tables().items():
            n = " + ".join(f"count({_ident(c)})" for c, k in cols.items() if k != "tag")
            if n:
                total += sum(int(r["n"] or 0) for r in self.tgt._sql(
                    f"SELECT {n} AS n FROM {_ident(t)} WHERE {self._range(a, b)} AND \"connection\" IS NOT NULL"))
        return total

    def values(self, a, b):
        """Je Tabelle alle Spalten, zeilenweise als JSON gelesen (ohne die Mengengrenze der Verlaufsabfragen)."""
        from .influx3 import _FileLimit, _ident, _message
        for t, cols in self._tables().items():
            tags = sorted(c for c, k in cols.items() if k == "tag" and c != "connection")
            fields = [(c, k) for c, k in cols.items() if k != "tag"]
            if not fields:
                continue
            # Ersatznamen, damit eine Variable „t“ oder „time“ nicht mit der Zeit zusammenfällt
            sel = ", ".join(['CAST(time AS BIGINT) AS "t"', '"connection" AS "c"',
                             *(f'{_ident(c)} AS "g{i}"' for i, c in enumerate(tags)),
                             *(f'{_ident(c)} AS "f{i}"' for i, (c, _) in enumerate(fields))])
            q = f"SELECT {sel} FROM {_ident(t)} WHERE {self._range(a, b)} AND \"connection\" IS NOT NULL"
            with self.tgt._request("POST", "/api/v3/query_sql", timeout=TIMEOUT_S, stream=True,
                                   json={"db": self.tgt._db, "q": q, "format": "jsonl"}) as r:
                if r.status_code != 200:
                    text = _error_text(r)
                    if "file limit" in text:
                        raise _FileLimit(_message(text))
                    raise RuntimeError(f"({r.status_code}) {_message(text)}")
                lines = _Lines(r, ROW3_MAX)
                for line in lines:
                    lines.done()
                    if not line.strip():
                        continue
                    d = json.loads(line)
                    ts, conn = int(d["t"]) // 1_000_000, d["c"]
                    tg = tuple((c, d[f"g{i}"]) for i, c in enumerate(tags) if d.get(f"g{i}"))
                    for i, (c, k) in enumerate(fields):
                        v = d.get(f"f{i}")
                        if v is not None:
                            yield ts, t, conn, c, (float(v) if k == "num" else v), tg, None

    def names_as_stored(self, meas, conn, field):
        from .influx3 import _name, _table
        return _table(meas), _name(conn), _name(field)

    def tag_as_stored(self, s):
        from .influx3 import _name
        return _name(s)

    def prepare(self, existing_types):
        self._cols = self._tables()

    def kind(self, meas, conn, field):
        t, _, f = self.names_as_stored(meas, conn, field)
        k = (self._cols or {}).get(t, {}).get(f)
        return None if k == "tag" else k

    def write(self, records):
        try:
            return super().write(records)
        except DataRejected as e:
            return sum(len(r["fields"]) for r in records), str(e)

    def min_time(self):
        days = self.tgt._keep_days(self.cfg["params"])
        return time.time() - days * DAY if days else 0.0


# ================================================================ SQL-Server
class SqlIo(Io):
    """MSSQL, MariaDB, PostgreSQL und TimescaleDB in beiden Tabellenformaten."""

    def __init__(self, cfg, names):
        super().__init__(cfg, names)
        self.tgt.read_timeout_s = SQL_READ_S
        self.merge = self.tgt.wide          # sonst bekäme jede Spalte eine eigene Zeile
        self._tags: dict[str, tuple] = {}
        self._used: set[str] = set()        # Tabellen, in die geschrieben wurde
        self._cache: tuple[float, dict] = (0.0, {})

    def _rows(self, sql, args=()):
        """Abfrage in einer eigenen Transaktion, Zeilen blockweise. Bricht sie ab, wird die Verbindung verworfen."""
        c = self.tgt._conn()
        cur = c.cursor()
        try:
            self.tgt._read_session(cur)
            cur.execute(sql, args)
            while rows := cur.fetchmany(FETCH):
                yield from rows
        except GeneratorExit:   # nicht zu Ende gelesen: Rest der Antwort nicht der nächsten Abfrage überlassen
            self.tgt.close()
            raise
        except Exception:
            self.tgt.close()
            raise
        cur.close()
        c.rollback()

    def _tables(self) -> dict[str, dict[str, str]]:
        """{Tabelle: {spalte_klein: Spalte}} dieses Ziels, ohne etwas anzulegen. Bei „je Measurement“ werden auch
        Tabellen von Verbindungen gefunden, die es nicht mehr gibt."""
        if time.monotonic() - self._cache[0] < 30 and self._cache[1]:
            return self._cache[1]
        t = self.tgt
        cols: dict[str, dict[str, str]] = {}
        for tn, cn in self._rows(f"SELECT table_name, column_name FROM information_schema.columns "
                                 f"WHERE table_schema = {t.schema_sql}"):
            if _OWN_NAME.fullmatch(str(tn).lower()):
                cols.setdefault(str(tn), {})[str(cn).lower()] = str(cn)
        need = {"zeit", "verbindung", "tags"} | (set() if t.wide else {"measurement", "feld", "wert_num", "wert_text"})
        out = {}
        if not t.split:
            out = {n: c for n, c in cols.items() if n.lower() == t.table.lower() and need <= set(c)}
        else:
            single = {str(x["params"].get("table") or "messwerte").lower() for x in store.list_targets()
                      if issubclass(TARGET_TYPES.get(x["type"], object), SqlTarget)
                      and (x["params"].get("split") or SPLIT_ONE) == SPLIT_ONE}
            prefix = (t.params.get("prefix") or "").strip().lower()
            for n, c in cols.items():
                if not (need <= set(c) and n.lower().startswith(prefix)) or n.lower() in single or (t.wide and "wert_num" in c):
                    continue
                if not t.wide:   # Zeilen nennen ihr Measurement selbst: Gehört die Tabelle dazu?
                    m = [r[0] for r in self._rows(f"SELECT MIN(measurement) FROM {t.q(n)}")]
                    if not m or m[0] is None or t.table_for(m[0]) != n.lower():
                        continue
                out[n] = c
        self._cache = (time.monotonic(), out)
        return out

    def _window(self, a, b):
        ph = self.tgt.paramstyle
        return f"zeit >= {ph} AND zeit < {ph}", (self.tgt._ts(a * 1000), self.tgt._ts(b * 1000))

    def _bounds(self, a, b) -> tuple[float, float] | None:
        w, args = self._window(a, b)
        found = [(self.tgt._ms(lo) / 1000, self.tgt._ms(hi) / 1000) for t in self._tables()
                 for lo, hi in self._rows(f"SELECT MIN(zeit), MAX(zeit) FROM {self.tgt.q(t)} WHERE {w}", args) if lo is not None]
        return (min(x for x, _ in found), max(y for _, y in found)) if found else None

    def first(self, a, b):
        r = self._bounds(a, b)
        return r[0] if r else None

    def _wide_cols(self, cols) -> list[str]:
        return [real for low, real in cols.items() if low not in ("id", "zeit", "verbindung", "tags")
                and _OWN_NAME.fullmatch(low)]

    def _origin(self, table: str, conn: str, col: str) -> tuple[str, str]:
        """Spaltenformat: (Measurement, Variable) zu einer Spalte. Die Tabelle kennt beide nur gekürzt; den richtigen
        Namen weiß die Konfiguration, sonst bleibt es beim Spaltennamen."""
        hit = next(((m, v) for v, m in self.names.vars.get(conn, {}).items()
                    if self.tgt.col_for(v) == col.lower() and self.tgt.table_for(m) == table.lower()), None)
        if hit:
            return hit
        meas = self.names.meas.get(conn)
        if meas is None or self.tgt.table_for(meas) != table.lower():
            prefix = (self.tgt.params.get("prefix") or "").strip()
            meas = table[len(prefix):] if self.tgt.split else conn
        return meas, col

    _FILLED = "(wert_num IS NOT NULL OR wert_text IS NOT NULL)"

    def series(self, a, b):
        bounds = self._bounds(a, b)
        if not bounds:
            return []
        out: dict[tuple, dict] = {}
        q, sec = self.tgt.q, lambda v: self.tgt._ms(v) / 1000
        for t, cols in self._tables().items():
            x = bounds[0]
            wide = self._wide_cols(cols) if self.tgt.wide else []
            while x <= bounds[1]:
                w, args = self._window(x, min(b, x + SPAN_S))
                x += SPAN_S
                if not self.tgt.wide:
                    for m, c, n, lo, hi in self._rows(
                            f"SELECT measurement, verbindung, COUNT(*), MIN(zeit), MAX(zeit) FROM {q(t)} "
                            f"WHERE {w} AND {self._FILLED} GROUP BY measurement, verbindung", args):
                        _add(out, (m, c), int(n), sec(lo), sec(hi))
                elif wide:
                    for c, lo, hi, *ns in self._rows(
                            f"SELECT verbindung, MIN(zeit), MAX(zeit), {', '.join(f'COUNT({q(k)})' for k in wide)} "
                            f"FROM {q(t)} WHERE {w} GROUP BY verbindung", args):
                        for k, n in zip(wide, ns):
                            if n:
                                _add(out, (self._origin(t, c, k)[0], c), int(n), sec(lo), sec(hi))
        return _series_list(out)

    def count(self, a, b):
        w, args = self._window(a, b)
        total = 0
        for t, cols in self._tables().items():
            if not self.tgt.wide:
                sql = f"SELECT COUNT(*) FROM {self.tgt.q(t)} WHERE {w} AND {self._FILLED}"
            elif wide := self._wide_cols(cols):
                sql = f"SELECT {', '.join(f'COUNT({self.tgt.q(k)})' for k in wide)} FROM {self.tgt.q(t)} WHERE {w}"
            else:
                continue
            total += sum(int(n or 0) for r in self._rows(sql, args) for n in r)
        return total

    def _tag_tuple(self, raw) -> tuple:
        """JSON der Spalte tags -> Tupel; gleiche Texte kommen sehr oft vor."""
        if not raw:
            return ()
        hit = self._tags.get(raw)
        if hit is None:
            try:
                d = json.loads(raw)
            except ValueError:
                d = {}
            if len(self._tags) > 50_000:
                self._tags.clear()
            hit = self._tags[raw] = tuple(sorted((k, str(v)) for k, v in d.items() if v is not None)) if isinstance(d, dict) else ()
        return hit

    def values(self, a, b):
        w, args = self._window(a, b)
        tags = "CAST(tags AS TEXT)" if isinstance(self.tgt, PostgresTarget) else "tags"
        ms, q = self.tgt._ms, self.tgt.q
        for t, cols in self._tables().items():
            if not self.tgt.wide:
                unit = "einheit" if "einheit" in cols else "NULL"   # Spalte seit v0.24
                for z, m, c, f, num, txt, tg, u in self._rows(
                        f"SELECT zeit, measurement, verbindung, feld, wert_num, wert_text, {tags}, {unit} FROM {q(t)} "
                        f"WHERE {w} AND {self._FILLED}", args):
                    yield ms(z), m, c, f, (float(num) if num is not None else txt), self._tag_tuple(tg), u
                continue
            wide = self._wide_cols(cols)
            if not wide:
                continue
            origin: dict[str, list] = {}
            for z, c, tg, *vals in self._rows(f"SELECT zeit, verbindung, {tags}, {', '.join(q(k) for k in wide)} "
                                             f"FROM {q(t)} WHERE {w}", args):
                o = origin.get(c)
                if o is None:
                    o = origin[c] = [self._origin(t, c, k) for k in wide]
                ts, tt = ms(z), self._tag_tuple(tg)
                for (m, f), v in zip(o, vals):
                    if v is not None:
                        yield ts, m, c, f, (v if isinstance(v, str) else float(v)), tt, None

    # --- Ziel
    def names_as_stored(self, meas, conn, field):
        cut = self.tgt._cut
        if self.tgt.wide:
            return self.tgt.table_for(meas), cut(conn, 200), self.tgt.col_for(field)
        return cut(meas, 200), cut(conn, 200), cut(field, 200)

    def tag_as_stored(self, s):
        from .targets import _clean
        return _clean(s)

    def kind(self, meas, conn, field):
        """Nur im Spaltenformat hat eine Variable einen festen Typ."""
        if not self.tgt.wide:
            return None
        t = self.tgt.table_for(meas)
        cols = self.tgt._ensure_table(t)
        if self.tgt.col_for(field) not in cols:
            return None
        return "text" if self.tgt.col_for(field) in self.tgt._text_cols.get(t, set()) else "num"

    def write(self, records):
        n, why = super().write(records)
        self._cache = (0.0, {})
        for r in records:
            t = self.tgt.table_for(r["measurement"])
            self._used.add(t)
            if self.tgt.wide:   # Spaltengrenze der Datenbank erreicht: write() lässt solche Variablen aus
                cols = self.tgt._cols.get(t) or {}
                miss = sum(self.tgt.col_for(f) not in cols for f in r["fields"]) if cols else 0
                if miss:
                    n, why = n + miss, f"Tabelle {t} hat keinen Platz für weitere Spalten"
        return n, why

    def after(self, until):
        hook = getattr(self.tgt, "after_import", None)
        if hook and self._used:
            hook(sorted(self._used), until)


# ========================================================= Interne Datenbank
class SqliteIo(Io):
    def _read(self):
        """Eigene, nur lesende Verbindung; None = Datei gibt es nicht."""
        c = self.tgt._open(create=False)
        if c is not None:
            c.execute("PRAGMA query_only=1")
        return c

    def _each(self, fn):
        """fn(Verbindung, Reihe) für jede Reihe aufrufen und die Ergebnisse liefern. Je Reihe geht es über den
        Primärschlüssel, einen Index nur nach Zeit gibt es nicht."""
        c = self._read()
        if c is None:
            return
        try:
            for s in c.execute("SELECT id, measurement, verbindung, feld, tags, einheit FROM serien").fetchall():
                yield from fn(c, s)
        finally:
            c.close()

    _W = "FROM werte WHERE sid=? AND zeit>=? AND zeit<?"

    def series(self, a, b):
        out: dict[tuple, dict] = {}

        def fn(c, s):
            yield s, c.execute(f"SELECT COUNT(*), MIN(zeit), MAX(zeit) {self._W}", (s[0], int(a * 1000), int(b * 1000))).fetchone()
        for s, (n, lo, hi) in self._each(fn):
            if n:
                _add(out, (s[1], s[2]), n, lo / 1000, hi / 1000)
        return _series_list(out)

    def first(self, a, b):
        def fn(c, s):
            yield c.execute(f"SELECT MIN(zeit) {self._W}", (s[0], int(a * 1000), int(b * 1000))).fetchone()[0]
        lo = min((x for x in self._each(fn) if x is not None), default=None)
        return None if lo is None else lo / 1000

    def count(self, a, b):
        def fn(c, s):
            yield c.execute(f"SELECT COUNT(*) {self._W}", (s[0], int(a * 1000), int(b * 1000))).fetchone()[0]
        return sum(self._each(fn))

    def values(self, a, b):
        def fn(c, s):
            _, m, verb, f, tags, unit = s
            tg = tuple(sorted((k, str(v)) for k, v in json.loads(tags or "{}").items()))
            for z, num, txt in c.execute(f"SELECT zeit, num, txt {self._W}", (s[0], int(a * 1000), int(b * 1000))):
                yield z, m, verb, f, (num if num is not None else txt or ""), tg, unit
        return self._each(fn)

    def names_as_stored(self, meas, conn, field):
        from .internal_db import _clean
        return _clean(meas)[:200], _clean(conn)[:200], _clean(field)[:200]

    def room(self):
        c = self._read()
        try:
            limit, _ = self.tgt._limit(c)
            return max(0, limit - (0 if c is None else self.tgt.used_bytes(c))) if limit else None
        finally:
            if c is not None:
                c.close()


def make(cfg: dict, names: Names) -> Io:
    """Passende Klasse zum Datenbanktyp."""
    from .influx3 import Influx3Target
    from .internal_db import SqliteTarget
    cls = TARGET_TYPES[cfg["type"]]
    for base, io in ((InfluxTarget, Influx2Io), (Influx3Target, Influx3Io), (SqlTarget, SqlIo), (SqliteTarget, SqliteIo)):
        if issubclass(cls, base):
            return io(cfg, names)
    raise ValueError(f"Unbekannter Zieltyp {cfg['type']}")
