"""Schreibziele: InfluxDB 2.x, Microsoft SQL Server, MariaDB/MySQL, PostgreSQL; in eigenen Modulen die interne
Datenbank (app/internal_db.py), InfluxDB 3.x (app/influx3.py) und TimescaleDB (app/timescale.py).

Jedes Ziel hat einen eigenen Puffer und Schreib-Thread. Ist ein Ziel nicht
erreichbar, puffert es – erst im Speicher, dann auf der Festplatte (Größe
einstellbar, Standard 3 GB, übersteht Neustarts) – und schreibt nach, sobald
es wieder geht. Andere Ziele laufen unabhängig weiter.

Ein Datensatz (Record) ist neutral:
    {"measurement": str, "tags": {str: str}, "fields": {str: wert}, "ts_ms": int, "unit": str (optional)}
"""
from __future__ import annotations

import collections
import contextlib
import datetime as dt
import hashlib
import os
import json
import logging
import math
import re
import socket
import tempfile
import statistics
import threading
import time

from . import diag, eventlog, store
from .diskqueue import DiskQueue, disk_space
from .plugins.base import Field, safe_path, tls_fields

log = logging.getLogger(__name__)
MEM_MAX = 20_000          # ab so vielen Datensätzen im Speicher lagert der Schreib-Thread auf die Platte aus
MEM_HARD_MAX = 60_000     # Notbremse, falls der Schreib-Thread hängt: dann lagert der aufrufende Thread aus
DISK_RETRY_S = 10         # nach einem Schreibfehler des Festplatten-Puffers so lange nur im Speicher puffern
SPILL_AFTER_S = 30        # schlägt das Schreiben so lange fehl, wandert der Speicherpuffer auf die Platte
BATCH = 5000
DEFAULT_BUFFER_MB = 3072  # Festplatten-Puffer pro Datenbank


def buffer_settings() -> dict:
    """Größe und Warnschwelle des Festplatten-Puffers; Einstellung vor Umgebungsvariable vor Vorgabe."""
    s = store.get_setting("buffer", {}) or {}
    try:
        mb = float(s.get("max_mb") or os.environ.get("BUFFER_MAX_MB") or DEFAULT_BUFFER_MB)
    except ValueError:
        mb = DEFAULT_BUFFER_MB
    return {"max_mb": max(10.0, mb), "warn_pct": float(s.get("warn_pct") or 80)}


def buffer_dir() -> str:
    """Ordner der Puffer-Dateien im Datenordner."""
    return os.path.join(os.path.dirname(os.path.abspath(store.DB_PATH)), "puffer")


def buffer_space() -> dict:
    """Platz für die Puffer: frei und Reserve in MB (None = nicht zu ermitteln); fits = alle aktiven Puffer
    könnten auf die eingestellte Größe wachsen, ohne die Reserve anzutasten."""
    sp = disk_space(buffer_dir())
    if sp is None:
        return {"disk_free_mb": None, "disk_reserve_mb": None, "fits": True}
    free, reserve = sp
    growth = sum(max(0, w.disk.max_bytes - w.disk.file_bytes()) for w in list(targets.workers.values()) if w.disk is not None)
    return {"disk_free_mb": round(free / 1048576), "disk_reserve_mb": round(reserve / 1048576),
            "fits": growth <= max(0, free - reserve)}


METRICS_MAX = 50 * 1048576   # /metrics von InfluxDB: höchstens so viel lesen …
METRICS_LINE = 65536         # … und so lange Zeilen


def _bounded_lines(raw, until: float, what: str = "/metrics"):
    """Zeilen einer HTTP-Antwort (urllib3) mit Gesamtgrenze für Zeit und Menge. read1 liefert, was gerade da ist:
    So greift die Zeitgrenze auch, wenn die Gegenstelle tröpfelt oder nie einen Zeilenumbruch schickt."""
    rest, total = b"", 0
    while True:
        block = raw.read1(65536, decode_content=False)
        if time.monotonic() > until:
            raise TimeoutError(f"Zeitüberschreitung bei {what}")
        if not block:
            break
        total += len(block)
        *lines, rest = (rest + block).split(b"\n")
        if total > METRICS_MAX or len(rest) > METRICS_LINE:
            raise ValueError(f"Antwort bei {what} ist zu groß oder hat ein falsches Format")
        yield from lines
    if rest:
        yield rest


def _api_msg(e) -> str:
    """Lesbarer Text aus einer InfluxDB-Fehlerantwort."""
    try:
        return json.loads(e.body).get("message") or str(e.reason)
    except Exception:
        return str(getattr(e, "reason", e))


class DataRejected(Exception):
    """Ziel lehnt Daten grundsätzlich ab -> verwerfen statt endlos wiederholen."""


class SizeUnavailable(Exception):
    """Datenbankgröße nicht zu ermitteln (Recht fehlt, nicht unterstützt); der Text wird angezeigt."""


NO_SIZE_RIGHT = "Dem Datenbankbenutzer fehlt das Recht, die Größe abzufragen"


class PartialWrite(Exception):
    """write() hat die ersten `done` Datensätze erledigt (geschrieben oder einzeln verworfen) und ist dann
    gescheitert. Der Worker entfernt sie aus dem Puffer, sonst würden sie beim Wiederholen doppelt geschrieben."""

    def __init__(self, done: int, cause: Exception):
        super().__init__(str(cause))
        self.done = done
        self.cause = cause


# Felder (InfluxDB-URL, Bucket, Measurement, Feld), die nicht per Pushdown aggregierbar sind (Text/Bool)
_SLOW_FIELDS: dict[tuple, float] = {}


# ====================================================================== Basis
class Target:
    type_id = ""
    label = ""
    description = ""
    fields: list[Field] = []

    def __init__(self, params: dict):
        self.params = params
        self._rejected = [0, None]   # beim letzten write() aussortierte Datensätze, letzte Meldung

    def write(self, records: list[dict]) -> None:
        """Stapel schreiben. Eine Ausnahme heißt: nichts geschrieben, der Aufrufer behält die Daten im Puffer
        (Teilerfolg siehe PartialWrite)."""
        raise NotImplementedError

    #: time.monotonic(), bis zu der eine Leseabfrage fertig sein muss (None = keine Gesamtfrist); setzt main
    deadline: float | None = None

    def check_deadline(self):
        """Zwischen mehreren Einzelabfragen eines Aufrufs: Gesamtfrist überschritten -> abbrechen."""
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise TimeoutError("Gesamtfrist der Abfrage überschritten – Zeitraum oder Variablen eingrenzen")

    def take_rejected(self) -> tuple[int, str | None]:
        """Anzahl und Grund der Datensätze, die write() einzeln verworfen hat (Rest wurde geschrieben)."""
        n, msg = getattr(self, "_rejected", (0, None))
        self._rejected = [0, None]
        return n, msg

    def test(self) -> dict:
        """Verbindung prüfen; liefert einen Text unter info oder wirft den Fehler."""
        raise NotImplementedError

    def close(self):
        pass

    #: Datensätze je Aufruf von write()
    batch = BATCH

    #: Verdichtung/Löschen alter Werte durch den Collector möglich (app/retention.py)?
    supports_retention = True

    #: kann Verlauf für den Viewer liefern?
    supports_history = False

    def history(self, measurement: str, connection: str, fields: list[str], start: float, end: float,
                bucket_s: int, agg: str = "mean") -> dict[str, list[list]]:
        """-> {feld: [[ts_ms, mittelwert], ...]}; agg="max" = höchster Wert je Raster (Zählerstände);
        agg="stats" = [[ts_ms, mittel, min, max, anzahl], ...] (echte Spitzen je Raster, nur lesend)"""
        raise NotImplementedError

    def extremes(self, measurement: str, connection: str, fields: list[str], start: float, end: float) -> dict:
        """-> {feld: {"n", "mean", "min", "max", "min_ms", "max_ms"}} über den ganzen Zeitraum (exakt, nur lesend)"""
        raise NotImplementedError

    def stored_fields(self, measurements: list[str], connection: str, start: float, end: float) -> list[dict]:
        """Was in der Datenbank zu dieser Verbindung liegt (auch gelöschte/umbenannte Variablen), nur lesend.
        -> [{"measurement", "field", "count"?, "last_ms"?}]"""
        raise NotImplementedError

    def size(self) -> dict:
        """Belegter Speicher, nur lesend und billig (Systemtabellen): {"used": Bytes, "limit"?: Bytes,
        "limit_kind"?: "max_size" | "disk" | "edition" | "files"}; SizeUnavailable, wenn nicht zu ermitteln."""
        raise SizeUnavailable("Dieser Datenbanktyp meldet keine Größe")

    @classmethod
    def describe(cls):
        """Beschreibung für die Oberfläche, die daraus das Formular baut."""
        return {"type_id": cls.type_id, "label": cls.label, "description": cls.description,
                "fields": [f.to_dict() for f in cls.fields]}


# ================================================================== InfluxDB
def _lp(s) -> str:
    """Name für Line Protocol: Ein Backslash vor einem Trennzeichen oder am Ende ist dort nicht darstellbar. Die ganze
    Anfrage würde abgelehnt, mit den Werten aller Verbindungen."""
    return re.sub(r"\\(?=[,= ]|$)", "/", _clean(str(s)))


class InfluxTarget(Target):
    type_id = "influxdb"
    label = "InfluxDB 2.x"
    description = ("Measurement = Verbindungsname, Tags = connection + eigene Tags, Felder = Variablen. "
                   "InfluxDB 1.8: Token als benutzer:passwort, Bucket als datenbank/autogen, Organisation leer.")
    fields = [
        Field("url", "URL", required=True, help="z. B. http://192.168.178.60:8086"),
        Field("org", "Organisation"),
        Field("bucket", "Bucket", required=True),
        Field("token", "API-Token", "password"),
        Field("unit_tag", "Einheit als Tag „unit“ schreiben", "bool", False,
              help="Schreibt die Einheit der Variable (W, kWh, °C …) als Tag unit. Grafana zeigt sie dann im Namen an. "
                   "Achtung: Für bestehende Reihen entsteht beim Einschalten eine neue Serie (anderer Tag-Satz)."),
    ]

    def _client(self, timeout=10000):
        from influxdb_client import InfluxDBClient
        p = self.params
        return InfluxDBClient(url=p.get("url", "").strip().rstrip("/"), token=(p.get("token") or "").strip(),
                              org=(p.get("org") or "").strip(), timeout=timeout)

    def write(self, records):
        from influxdb_client import Point, WritePrecision
        from influxdb_client.client.write_api import SYNCHRONOUS
        from influxdb_client.rest import ApiException
        pts = []
        unit_tag = bool(self.params.get("unit_tag"))
        for r in records:
            # _clean: Ein einzelnes Surrogat ließe sich nicht als UTF-8 senden und blockierte den ganzen Puffer
            p = Point(_lp(r["measurement"]))
            for k, v in r["tags"].items():
                p.tag(_lp(k), _lp(v) if isinstance(v, str) else v)
            if unit_tag and r.get("unit") and "unit" not in r["tags"]:   # eigener Tag „unit“ hat Vorrang
                p.tag("unit", _lp(r["unit"]))
            for k, v in r["fields"].items():
                p.field(_lp(k), _clean(v) if isinstance(v, str) else v)
            pts.append(p.time(r["ts_ms"], WritePrecision.MS))
        try:
            # Client je Ziel wiederverwenden (Keep-Alive statt neuer TCP-Verbindung je Stapel)
            if getattr(self, "_wcli", None) is None:
                self._wcli = self._client()
                self._wapi = self._wcli.write_api(write_options=SYNCHRONOUS)
            self._wapi.write(bucket=self.params["bucket"].strip(), org=(self.params.get("org") or "").strip(),
                             record=pts, write_precision=WritePrecision.MS)
        except ApiException as e:
            if e.status == 413 and len(records) > 1:   # Anfrage zu groß: in Hälften noch einmal
                mid = len(records) // 2
                rejected = None
                for part in (records[:mid], records[mid:]):
                    try:
                        self.write(part)
                    except DataRejected as x:
                        rejected = x
                if rejected is not None:
                    raise rejected from None
                return
            if e.status in (400, 413, 422):
                raise DataRejected(f"({e.status}) {_api_msg(e)}")
            self.close()
            raise RuntimeError(f"({e.status}) {_api_msg(e)}")
        except Exception:
            self.close()   # beim nächsten Versuch neu verbinden
            raise

    def close(self):
        """Verbindung schließen; das nächste write() öffnet eine neue."""
        cli = getattr(self, "_wcli", None)
        self._wcli = self._wapi = None
        if cli is not None:
            try:
                cli.close()
            except Exception:
                pass

    supports_history = True

    @staticmethod
    def _fs(x):
        # auch ${ entschärfen: Flux wertet ${…} in Zeichenketten sonst als Ausdruck aus
        return '"' + str(x).replace("\\", "\\\\").replace('"', '\\"').replace("${", "\\${") + '"'

    def _src(self, measurement, connection, fields, start, end, numeric):
        """Quelle mit Filtern. numeric=False: ohne Typfilter/Umwandlung, damit InfluxDB Fenster-Aggregate in der
        Speicher-Engine rechnet (Pushdown, ~100x schneller). Scheitert das an Text- oder Bool-Feldern, fragt
        _typed() diese Felder einzeln mit numeric=True ab (Text fällt weg, Bool wird 0/1)."""
        fs = self._fs
        flt = " or ".join(f"r._field == {fs(_lp(f))}" for f in fields)
        q = f"""from(bucket: {fs(self.params['bucket'].strip())})
  |> range(start: {int(start)}, stop: {int(end) + 1})
  |> filter(fn: (r) => r._measurement == {fs(_lp(measurement))} and r.connection == {fs(_lp(connection))} and ({flt}))"""
        if numeric:
            q += """
  |> filter(fn: (r) => types.isType(v: r._value, type: "float") or types.isType(v: r._value, type: "int") or types.isType(v: r._value, type: "bool"))
  |> map(fn: (r) => ({r with _value: float(v: r._value)}))"""
        return q

    def _typed(self, measurement, fields, build, collect, bools=None):
        """build(fields, numeric) -> Flux; collect(records) sammelt. Erst alle Felder schnell (Pushdown); scheitert
        das an einem Typ, je Feld schnell und nur die betroffenen Felder zusammen langsam. Text-/Bool-Felder werden
        gemerkt (_SLOW_FIELDS), damit nicht jeder Aufruf erneut je Feld probiert. Verbindungsfehler und
        Zeitüberschreitungen werden nicht wiederholt.
        bools(query, felder) -> erledigte Felder: schneller Weg für reine Bool-Felder statt des langsamen."""
        from influxdb_client.rest import ApiException
        org = (self.params.get("org") or "").strip()
        base = (self.params.get("url", "").strip(), self.params.get("bucket", "").strip(), measurement)
        known = time.time() - 86400          # nach einem Tag neu probieren (Feldtyp kann sich ändern)
        slow = [f for f in fields if _SLOW_FIELDS.get((*base, f), 0) > known]
        fast = [f for f in fields if f not in slow]
        new_slow = []
        with self._client(timeout=30000) as c:
            qa = c.query_api()

            def run(fl, numeric):
                recs = [r for t in qa.query(build(fl, numeric), org=org) for r in t.records]
                collect(recs)
            if fast:
                try:
                    run(fast, False)
                except ApiException as e:
                    if e.status in (401, 403, 404):   # Token/Bucket: Wiederholen hilft nicht
                        raise
                    for f in fast:
                        self.check_deadline()
                        try:
                            run([f], False)
                        except ApiException as e2:
                            if e2.status in (401, 403, 404):
                                raise
                            slow.append(f)
                            new_slow.append(f)
            if slow and bools:
                self.check_deadline()
                try:
                    done = bools(lambda q: [r for t in qa.query(q, org=org) for r in t.records], slow)
                    slow = [f for f in slow if f not in done]
                except ApiException as e:   # z. B. Feldtyp wechselt im Zeitraum: langsamer Weg
                    if e.status in (401, 403, 404):
                        raise
            if slow:
                self.check_deadline()
                run(slow, True)
        # Erst merken, wenn der langsame Weg ging: Sonst lag es an der Abfrage und nicht am Feldtyp
        if len(_SLOW_FIELDS) > 10000:
            _SLOW_FIELDS.clear()
        for f in new_slow:
            _SLOW_FIELDS[(*base, f)] = time.time()

    @staticmethod
    def _series_key(rec):
        """Kennung der Reihe aus allen Tags, damit mean, min, max und count derselben Reihe zusammenfinden."""
        return tuple(sorted((k, str(v)) for k, v in rec.values.items()
                            if k not in ("_time", "_value", "result", "table", "a", "_start", "_stop")))

    def history(self, measurement, connection, fields, start, end, bucket_s, agg="mean"):
        """Verlauf je Feld, auf Raster von bucket_s verdichtet. agg: mean, max oder stats (Mittel, Min, Max,
        Anzahl)."""
        every = max(1, int(bucket_s))
        fns = ["mean", "min", "max", "count"] if agg == "stats" else ["max" if agg == "max" else "mean"]

        def build(fl, numeric):
            src = self._src(measurement, connection, fl, start, end, numeric)
            parts = [f"""{src}
  |> aggregateWindow(every: {every}s, fn: {fn}, createEmpty: false, timeSrc: "_start")
  |> map(fn: (r) => ({{r with _value: float(v: r._value), a: "{fn}"}}))""" for fn in fns]
            return 'import "types"\n' + (parts[0] if len(parts) == 1 else f"union(tables: [{', '.join(parts)}])")
        acc: dict = {}   # (feld, ts, serie) -> {fn: wert}

        def collect(recs):
            for rec in recs:
                ts = int(rec.get_time().timestamp() * 1000)
                acc.setdefault((rec.get_field(), ts, self._series_key(rec)), {})[rec.values.get("a")] = rec.get_value()

        def bools(query, slow):
            """Bool-Felder: InfluxDB zählt je Raster alle Werte und die mit true (beides in der Speicher-Engine).
            Der allgemeine Weg liest jeden Einzelwert und bricht bei vielen Werten nach 30 s ab."""
            src = self._src(measurement, connection, slow, start, end, False)
            types: dict = {}
            for r in query(f"union(tables: [{src} |> first() |> map(fn: (r) => ({{r with _value: string(v: r._value), a: \"s\"}})), "
                           f"{src} |> last() |> map(fn: (r) => ({{r with _value: string(v: r._value), a: \"s\"}}))])"):
                types.setdefault(r.get_field(), set()).add(r.get_value())
            cand = [f for f, v in types.items() if v <= {"true", "false"}]
            if not cand:
                return []
            src = self._src(measurement, connection, cand, start, end, False)
            win = f'aggregateWindow(every: {every}s, fn: count, createEmpty: false, timeSrc: "_start")'
            cnt: dict = {}
            for rec in query(f"""union(tables: [{src}
  |> {win} |> map(fn: (r) => ({{r with a: "n"}})), {src}
  |> filter(fn: (r) => r._value == true)
  |> {win} |> map(fn: (r) => ({{r with a: "t"}}))])"""):
                ts = int(rec.get_time().timestamp() * 1000)
                cnt.setdefault((rec.get_field(), ts, self._series_key(rec)), {})[rec.values.get("a")] = int(rec.get_value())
            for k, d in cnt.items():
                n, t = d.get("n", 0), d.get("t", 0)
                if n:
                    acc[k] = {"mean": t / n, "min": float(t == n), "max": float(t > 0), "count": n}
            return cand
        self._typed(measurement, fields, build, collect, bools)
        merged: dict = {}   # (feld, ts) -> Liste je Serie
        for (f, ts, _), d in acc.items():
            merged.setdefault((f, ts), []).append(d)
        out = {f: [] for f in fields}
        for (f, ts), lst in merged.items():
            if agg == "stats":
                lst = [d for d in lst if d.get("count") and d.get("mean") is not None]
                if not lst:
                    continue
                n = sum(int(d["count"]) for d in lst)
                out.setdefault(f, []).append([ts, sum(d["mean"] * int(d["count"]) for d in lst) / n,
                                              min(d["min"] for d in lst), max(d["max"] for d in lst), n])
            else:
                vals = [d[fns[0]] for d in lst if d.get(fns[0]) is not None]
                if vals:
                    out.setdefault(f, []).append([ts, max(vals) if agg == "max" else sum(vals) / len(vals)])
        for v in out.values():
            v.sort()
        return out

    def extremes(self, measurement, connection, fields, start, end):
        """Exakte Kennwerte je Feld mit den Zeitpunkten von Minimum und Maximum."""
        fns = ["min", "max", "sum", "count"]

        def build(fl, numeric):
            src = self._src(measurement, connection, fl, start, end, numeric)
            # group + Selektor/Summe/Anzahl rechnet InfluxDB in der Speicher-Engine; min/max behalten _time
            parts = [f"""{src}
  |> group(columns: ["_field"])
  |> {fn}()
  |> map(fn: (r) => ({{_field: r._field, _time: {"r._time" if fn in ("min", "max") else "r._stop"}, _value: float(v: r._value), a: "{fn}"}}))"""
                     for fn in fns]
            return f'import "types"\nunion(tables: [{", ".join(parts)}])'
        acc: dict = {}

        def collect(recs):
            for rec in recs:
                acc.setdefault(rec.get_field(), {})[rec.values.get("a")] = (rec.get_value(), rec.get_time())
        self._typed(measurement, fields, build, collect)
        out = {}
        for f, d in acc.items():
            n = int(d.get("count", (0,))[0] or 0)
            if not n or "min" not in d or "max" not in d:
                continue
            out[f] = {"n": n, "mean": d["sum"][0] / n if "sum" in d else None,
                      "min": d["min"][0], "max": d["max"][0],
                      "min_ms": int(d["min"][1].timestamp() * 1000), "max_ms": int(d["max"][1].timestamp() * 1000)}
        return out

    def stored_fields(self, measurements, connection, start, end):
        """Felder mit Werten im Zeitraum und Zeitpunkt des letzten Werts."""
        fs = self._fs
        if not measurements:
            return []
        mf = " or ".join(f"r._measurement == {fs(m)}" for m in measurements)
        q = f"""from(bucket: {fs(self.params['bucket'].strip())})
  |> range(start: {int(start)}, stop: {int(end) + 1})
  |> filter(fn: (r) => ({mf}) and r.connection == {fs(connection)})
  |> group(columns: ["_measurement", "_field"])
  |> last()
  |> keep(columns: ["_time", "_measurement", "_field"])"""
        out = {}
        with self._client(timeout=30000) as c:
            for table in c.query_api().query(q, org=(self.params.get("org") or "").strip()):
                for rec in table.records:
                    k = (rec.get_measurement(), rec.get_field())
                    ts = int(rec.get_time().timestamp() * 1000)
                    if k not in out or out[k] < ts:
                        out[k] = ts
        return [{"measurement": m, "field": f, "last_ms": ts} for (m, f), ts in sorted(out.items())]

    def size(self):
        """Größe des Buckets aus /metrics (InfluxDB 2.x OSS, storage_shard_disk_size). Eine Grenze kennt InfluxDB nicht."""
        import requests
        from influxdb_client.rest import ApiException
        limit_s = getattr(self, "read_timeout_s", 10)
        bucket = self.params["bucket"].strip()
        with self._client(timeout=limit_s * 1000) as c:
            try:
                found = c.buckets_api().find_buckets(name=bucket, org=(self.params.get("org") or "").strip() or None).buckets
            except ApiException as e:
                if e.status in (401, 403):
                    raise SizeUnavailable("Der InfluxDB-Token darf den Bucket nicht lesen, daher ist die Größe nicht abrufbar")
                if e.status == 404:
                    raise SizeUnavailable("Diese InfluxDB meldet keine Bucket-Größe (Version 1.x oder /metrics abgeschaltet)")
                raise
        if not found:
            raise SizeUnavailable("Der InfluxDB-Token darf den Bucket nicht lesen, daher ist die Größe nicht abrufbar")
        key = f'bucket="{found[0].id}"'
        total, hit, until = 0.0, False, time.monotonic() + limit_s
        with requests.Session() as s:
            s.trust_env = False   # wie der InfluxDB-Client; der Token geht nicht mit
            with s.get(self.params["url"].strip().rstrip("/") + "/metrics", timeout=limit_s, stream=True,
                       allow_redirects=False, headers={"Accept-Encoding": "identity"}) as r:
                if r.status_code == 200:
                    for line in _bounded_lines(r.raw, until):
                        if line.startswith(b"storage_shard_disk_size{") and key in line.decode("utf-8", "replace"):
                            total += float(line.rsplit(b" ", 1)[1])
                            hit = True
        if not hit:
            raise SizeUnavailable("Diese InfluxDB meldet keine Bucket-Größe (Version 1.x oder /metrics abgeschaltet)")
        return {"used": int(total)}

    def test(self):
        """Prüft der Reihe nach Erreichbarkeit, Token, Organisation, Bucket und Schreibrecht, damit die
        Meldung sagt, woran es liegt."""
        from influxdb_client import Point, WritePrecision
        from influxdb_client.client.write_api import SYNCHRONOUS
        from influxdb_client.rest import ApiException
        cfg = self.params
        with self._client() as c:
            if not c.ping():
                raise RuntimeError(f"InfluxDB unter {cfg.get('url')} nicht erreichbar (Ping fehlgeschlagen)")
            version = c.version()
            token = (cfg.get("token") or "").strip()
            hint = f"Token: {len(token)} Zeichen" if token else "Token ist leer"
            bucket, org = cfg["bucket"].strip(), (cfg.get("org") or "").strip()
            try:
                buckets = c.buckets_api().find_buckets(name=bucket, org=org or None).buckets or []
            except ApiException as e:
                if e.status == 401:
                    raise RuntimeError(f"Token wird abgelehnt (401). {hint}. Token vollständig kopiert? "
                                       "Gehört er zu dieser InfluxDB?")
                if e.status == 404:
                    try:
                        orgs = [o.name for o in c.organizations_api().find_organizations()]
                    except Exception:
                        orgs = []
                    if org and orgs and org not in orgs:
                        raise RuntimeError(f"Organisation '{org}' nicht gefunden. Vorhanden: {', '.join(orgs)}")
                    raise RuntimeError(f"Bucket '{bucket}' nicht gefunden (Groß-/Kleinschreibung beachten)")
                raise RuntimeError(f"Bucket-Abfrage fehlgeschlagen ({e.status}): {_api_msg(e)}")
            if not buckets:
                raise RuntimeError(f"Bucket '{bucket}' in Organisation '{org}' nicht gefunden oder nicht sichtbar")
            p = Point("datacollector_selftest").field("ok", 1.0).time(time.time_ns(), WritePrecision.NS)
            try:
                c.write_api(write_options=SYNCHRONOUS).write(bucket=bucket, org=org, record=p)
            except ApiException as e:
                raise RuntimeError(f"Schreiben abgelehnt ({e.status}): {_api_msg(e)}. Token braucht Schreibrecht.")
        return {"info": f"InfluxDB {version}, Testpunkt in 'datacollector_selftest' geschrieben"}


# ======================================================================= SQL
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")
SPLIT_ONE = "Eine Tabelle für alle Werte"
SPLIT_MEAS = "Eigene Tabelle je Measurement"
_BAD_CHARS = re.compile("[\x00\ud800-\udfff]")


def _tags_json(tags: dict):
    """Tags als JSON (ohne connection) für die Spalte tags; Schlüssel/Werte bereinigt (PostgreSQL-JSONB lehnt
    \\u0000 ab)."""
    return json.dumps({_clean(str(k)): (_clean(v) if isinstance(v, str) else v) for k, v in tags.items()}, ensure_ascii=False) if tags else None


def _clean(s: str) -> str:
    """NUL entfernen (PostgreSQL lehnt es ab) und einzelne UTF-16-Surrogate (z. B. JSON "\\ud83d" per MQTT/HTTP,
    nicht als UTF-8 kodierbar) durch U+FFFD ersetzen. Sonst blockierte ein solcher Wert das Ziel dauerhaft."""
    if not _BAD_CHARS.search(s):
        return s
    return _BAD_CHARS.sub(lambda m: "" if m.group() == "\x00" else "\ufffd", s)


LAYOUT_ROWS = "Zeilen: eine Zeile pro Wert"
LAYOUT_COLS = "Spalten: eine Spalte pro Variable"
_UML = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})
_RESERVED_COLS = {"id", "zeit", "verbindung", "measurement", "tags"}
UNIT_LEN = 16


def sql_name(name: str, maxlen: int = 60) -> str:
    """Beliebigen Namen in einen sicheren SQL-Bezeichner umwandeln (klein, a-z0-9_)."""
    n = re.sub(r"[^a-z0-9_]+", "_", (name or "").translate(_UML).lower()).strip("_")
    if not n or not n[0].isalpha():
        n = "t_" + n
    return n[:maxlen]


class SqlTarget(Target):
    """Zwei Tabellenformate, wahlweise eine Tabelle oder eine Tabelle je Measurement:

    Zeilen (lang):  zeit (UTC), measurement, verbindung, feld, wert_num, wert_text, tags (JSON), einheit
    Spalten (breit): zeit (UTC), verbindung, tags + eine Spalte je Variable
    Fehlende Tabellen und (im Spaltenformat) fehlende Spalten werden automatisch angelegt.
    """
    default_port = 0
    paramstyle = "%s"
    fields_extra: list[Field] = []
    num_type = "DOUBLE PRECISION"
    text_type = "VARCHAR(1000)"
    unit_type = "VARCHAR(16)"
    add_col = "ADD COLUMN"
    max_cols = 400

    def __init_subclass__(cls, **kw):
        """Formularfelder zusammensetzen: gemeinsame für alle SQL-Datenbanken plus fields_extra der
        Unterklasse."""
        super().__init_subclass__(**kw)
        if cls.default_port:
            cls.fields = [
                Field("host", "Server", required=True),
                Field("port", "Port", "number", cls.default_port),
                Field("database", "Datenbank", required=True),
                Field("user", "Benutzer", required=True),
                Field("password", "Passwort", "password"),
                *cls.fields_extra,
                Field("split", "Tabellen", "select", SPLIT_ONE, options=[SPLIT_ONE, SPLIT_MEAS],
                      help="„Je Measurement“: Tabellenname = Measurement der Verbindung bzw. Variable "
                           "(z. B. Measurement „pv“ → Tabelle pv). So lassen sich Werte auf mehrere Tabellen verteilen."),
                Field("table", "Tabelle", default="messwerte",
                      help="Bei „Eine Tabelle“: deren Name. Wird automatisch angelegt, falls nicht vorhanden."),
                Field("prefix", "Präfix für Tabellennamen", default="",
                      help="Nur bei „je Measurement“, z. B. dc_ → dc_pv, dc_wallbox"),
                Field("layout", "Format", "select", LAYOUT_ROWS, options=[LAYOUT_ROWS, LAYOUT_COLS],
                      help="Spalten: je Zeitpunkt eine Zeile, jede Variable eine eigene Spalte (neue Variablen = neue Spalte, automatisch)."),
            ]

    def __init__(self, params):
        super().__init__(params)
        self.conn = None
        self._cols: dict[str, dict[str, str]] = {}   # Tabelle -> {spalte_klein: spalte}
        self._text_cols: dict[str, set] = {}          # Tabelle -> Textspalten (klein)
        self._warned: set = set()
        self._no_unit: set = set()                    # Tabellen, in denen die Spalte einheit fehlt und nicht anlegbar ist
        self._no_split_until = 0.0                    # bis dahin abgelehnte Stapel nicht erneut aufteilen

    # --- Einstellungen ---
    @property
    def table(self):
        t = (self.params.get("table") or "messwerte").strip()
        if not _IDENT.match(t):
            raise ValueError("Tabellenname nur aus Buchstaben, Ziffern und _ (max. 63 Zeichen)")
        return t

    @property
    def split(self):
        """Eine Tabelle je Measurement statt einer für alle?"""
        return self.params.get("split") == SPLIT_MEAS

    @property
    def wide(self):
        """Spaltenformat (je Variable eine Spalte) statt Zeilenformat?"""
        return self.params.get("layout") == LAYOUT_COLS

    def table_for(self, measurement: str) -> str:
        """Tabelle, in der die Werte eines Measurements liegen."""
        if not self.split:
            return self.table
        prefix = (self.params.get("prefix") or "").strip()
        if prefix and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,20}", prefix):
            raise ValueError("Präfix nur aus Buchstaben, Ziffern und _ (max. 21 Zeichen)")
        return (prefix.lower() + sql_name(measurement, 60 - len(prefix)))

    @staticmethod
    def col_for(field: str) -> str:
        """Spaltenname einer Variable im Spaltenformat; belegte Namen bekommen „v_“ davor."""
        c = sql_name(field, 60)
        return "v_" + c if c in _RESERVED_COLS else c

    # --- je Datenbank ---
    def q(self, ident: str) -> str:
        """Bezeichner für SQL. Das Begrenzungszeichen muss verdoppelt werden, der Name kann aus der Datenbank stammen."""
        raise NotImplementedError

    def _open(self):
        raise NotImplementedError

    def _create_sql(self, t: str) -> list[str]:
        """SQL zum Anlegen der Tabelle im Zeilenformat."""
        raise NotImplementedError

    def _create_wide_sql(self, t: str) -> list[str]:
        """SQL zum Anlegen der Tabelle im Spaltenformat."""
        raise NotImplementedError

    def _ts(self, ts_ms):
        """Zeitpunkt als UTC ohne Zeitzone, so stehen die Zeiten in der Tabelle."""
        return dt.datetime.fromtimestamp(ts_ms / 1000, tz=dt.timezone.utc).replace(tzinfo=None)

    # --- gemeinsam ---
    def _conn(self):
        if self.conn is None:
            self.conn = self._open()
            self._cols = {}
        return self.conn

    #: SQL-Ausdruck für das aktuelle Schema (information_schema)
    schema_sql = "current_schema()"
    #: Spalte tags in GROUP BY (MSSQL kann NVARCHAR(MAX) nicht gruppieren)
    tags_group_sql = "tags"

    def _existing_cols(self, cur, t):
        """Spalten der Tabelle {klein: wirklicher Name}. Fehler, wenn es die Tabelle nicht gibt."""
        cur.execute(f"SELECT * FROM {self.q(t)} WHERE 1=0")
        cur.fetchall()
        names = {d[0].lower(): d[0] for d in cur.description}
        # Spaltentypen merken (Text oder Zahl), damit nie ein Text in eine Zahlenspalte geschrieben wird
        ph = self.paramstyle
        cur.execute(f"SELECT column_name, data_type FROM information_schema.columns "
                    f"WHERE table_schema = {self.schema_sql} AND LOWER(table_name) = {ph}", (t.lower(),))
        self._text_cols[t] = {str(n).lower() for n, typ in cur.fetchall()
                              if re.search(r"char|text|json", str(typ), re.I)}
        return names

    def _ensure_table(self, t):
        """Tabelle anlegen, falls sie fehlt; Spalten merken."""
        if t in self._cols:
            return self._cols[t]
        c = self._conn()
        cur = c.cursor()
        try:
            for sql in (self._create_wide_sql(t) if self.wide else self._create_sql(t)):
                cur.execute(sql)
            self._after_create(cur, t)
            c.commit()
            self._cols[t] = self._existing_cols(cur, t)
            c.rollback()
        finally:
            cur.close()
        return self._cols[t]

    def _after_create(self, cur, t):
        """Nach dem Anlegen, noch in derselben Transaktion; auch bei Tabellen, die es schon gab (TimescaleDB)."""
        pass

    def _ensure_cols(self, t, wanted: dict[str, bool]):
        """wanted: spalte -> ist_text. Fehlende Spalten per ALTER TABLE anlegen."""
        cols = self._ensure_table(t)
        missing = [(cn, is_text) for cn, is_text in wanted.items() if cn not in cols]
        if not missing:
            return cols
        room = self.max_cols - len(cols)
        if len(missing) > room:   # Spaltenlimit der Datenbank nicht sprengen (sonst hinge der Puffer)
            if (t, "max") not in self._warned:
                self._warned.add((t, "max"))
                log.warning("SQL: Tabelle %s hat %d Spalten, %d neue Variablen werden nicht geschrieben "
                            "(Grenze %d). Measurement aufteilen oder Zeilenformat verwenden.",
                            t, len(cols), len(missing) - max(room, 0), self.max_cols)
            missing = missing[:max(room, 0)]
            if not missing:
                return cols
        c = self._conn()
        cur = c.cursor()
        try:
            for cn, is_text in missing:
                cur.execute(f"ALTER TABLE {self.q(t)} {self.add_col} {self.q(cn)} {self.text_type if is_text else self.num_type} NULL")
                log.info("SQL: Spalte %s in Tabelle %s angelegt", cn, t)
            c.commit()
            self._cols[t] = self._existing_cols(cur, t)
            c.rollback()
        finally:
            cur.close()
        return self._cols[t]

    def close(self):
        """Verbindung schließen und Wissen über Tabellen vergessen; sie könnten sich bis zum nächsten Mal
        geändert haben."""
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None
        self._cols = {}
        self._text_cols = {}

    @staticmethod
    def _cut(s: str, n: int) -> str:
        """Text bereinigen und auf die Spaltenlänge n kürzen (Zeichen; MSSQL zählt UTF-16-Einheiten)."""
        return _clean(s)[:n]

    def _val(self, v):
        """(Zahl, Text) für die Spalten wert_num/wert_text. NaN/±unendlich und zu große Zahlen werden NULL:
        SQL Server und MariaDB lehnen sie ab, und ein abgelehnter Stapel blockierte das Ziel dauerhaft."""
        if isinstance(v, bool):
            return (1.0 if v else 0.0), None
        if isinstance(v, (int, float)):
            try:
                f = float(v)
            except OverflowError:
                return None, None
            return (f if math.isfinite(f) else None), None
        return None, self._cut(str(v), 1000)

    def _rows(self, records):
        """Zeilenformat: {tabelle: [zeilen]}"""
        out = collections.defaultdict(list)
        for r in records:
            ts = self._ts(r["ts_ms"])
            tags = dict(r["tags"])
            verb = tags.pop("connection", "")
            tags_json = _tags_json(tags)
            t = self.table_for(r["measurement"])
            unit = self._cut(str(r.get("unit") or ""), UNIT_LEN) or None
            for feld, v in r["fields"].items():
                num, txt = self._val(v)
                if num is None and txt is None and not isinstance(v, str):
                    continue   # NaN/unendlich: kein Wert
                out[t].append((ts, self._cut(r["measurement"], 200), self._cut(verb, 200), self._cut(feld, 200),
                               num, txt, tags_json, unit))
        return out

    def _unit_col(self, t) -> bool:
        """Spalte „einheit“ (seit v0.24) in bestehenden Tabellen nachrüsten. Ohne ALTER-Recht: ohne Einheit weiter."""
        if (t, "einheit") in self._no_unit:
            return False
        cols = self._ensure_table(t)
        if "einheit" in cols:
            return True
        try:
            cur = self._conn().cursor()
            try:
                cur.execute(f"ALTER TABLE {self.q(t)} {self.add_col} {self.q('einheit')} {self.unit_type} NULL")
                self._conn().commit()
                self._cols[t] = self._existing_cols(cur, t)
                self._conn().rollback()
            finally:
                cur.close()
            log.info("SQL: Spalte einheit in Tabelle %s angelegt", t)
            return "einheit" in self._cols[t]
        except Exception as e:
            try:
                self._conn().rollback()
            except Exception:
                pass
            self._no_unit.add((t, "einheit"))
            log.warning("SQL: Spalte einheit in Tabelle %s konnte nicht angelegt werden (%s) - Einheit wird nicht "
                        "geschrieben. Spalte von Hand anlegen: %s NULL", t, str(e).splitlines()[0][:200] if str(e) else
                        type(e).__name__, self.unit_type)
            return False

    def _write_rows(self, cur, records):
        """Zeilenformat: je Wert eine Zeile."""
        for t, rows in self._rows(records).items():
            self._ensure_table(t)
            names = "zeit, measurement, verbindung, feld, wert_num, wert_text, tags"
            if self._unit_col(t):
                names += ", einheit"
            else:
                rows = [r[:7] for r in rows]
            self._insert(cur, t, names.split(", "), rows)

    def _insert(self, cur, t: str, names: list[str], rows: list[tuple]):
        """Zeilen in Tabelle t schreiben (names = Spaltennamen in Reihenfolge der Werte)."""
        ph = ",".join([self.paramstyle] * len(names))
        cur.executemany(f"INSERT INTO {self.q(t)} ({','.join(self.q(n) for n in names)}) VALUES ({ph})", rows)

    def _write_wide(self, cur, records):
        """Spaltenformat: je Zeitpunkt eine Zeile, fehlende Spalten werden angelegt."""
        # Werte desselben Zeitpunkts (gleiche Verbindung/Tags) zu einer Zeile zusammenfassen
        merged: dict = {}
        for r in records:
            t = self.table_for(r["measurement"])
            key = (t, r["ts_ms"], json.dumps(r["tags"], sort_keys=True, ensure_ascii=False))
            if key in merged:
                merged[key]["fields"].update(r["fields"])
            else:
                merged[key] = {"ts_ms": r["ts_ms"], "tags": r["tags"], "fields": dict(r["fields"])}
        by_table = collections.defaultdict(list)
        for (t, _, _), r in merged.items():
            by_table[t].append(r)
        for t, recs in by_table.items():
            wanted = {}
            for r in recs:
                for feld, v in r["fields"].items():
                    wanted.setdefault(self.col_for(feld), isinstance(v, str))
            cols = self._ensure_cols(t, wanted)
            # gleiche Spaltenmenge -> ein executemany
            groups = collections.defaultdict(list)
            for r in recs:
                tags = dict(r["tags"])
                verb = tags.pop("connection", "")
                vals = {}
                text_cols = self._text_cols.get(t, set())
                for feld, v in r["fields"].items():
                    cn = cols.get(self.col_for(feld))
                    if not cn:
                        continue
                    num, txt = self._val(v)
                    if num is None and txt is None:
                        continue   # NaN/unendlich: kein Wert
                    if cn.lower() in text_cols:
                        vals[cn] = txt if txt is not None else repr(num)
                    elif num is not None:
                        vals[cn] = num
                    else:   # Text in Zahlenspalte: umwandeln, sonst weglassen
                        try:
                            f = float(txt.replace(",", "."))
                            if not math.isfinite(f):
                                raise ValueError(txt)
                            vals[cn] = f
                        except ValueError:
                            if (t, cn) not in self._warned:
                                self._warned.add((t, cn))
                                log.warning("SQL: Text '%s' passt nicht in Zahlenspalte %s.%s - übersprungen", txt[:40], t, cn)
                if not vals:
                    continue
                key = tuple(sorted(vals))
                groups[key].append((self._ts(r["ts_ms"]), self._cut(verb, 200),
                                    _tags_json(tags), *[vals[k] for k in key]))
            for key, rows in groups.items():
                self._insert(cur, t, ["zeit", "verbindung", "tags", *key], rows)

    def write(self, records):
        """Stapel schreiben. Lehnt die Datenbank einen Wert ab, wird der Stapel halbiert, bis die schuldigen
        Datensätze gefunden sind; nur diese werden verworfen (sonst blockierte ein einziger Wert das Ziel
        dauerhaft). Verworfen wird aber nur, wenn im selben Aufruf auch etwas geschrieben wurde: scheitert
        alles (z. B. Tabelle passt nicht: NOT NULL, Fremdschlüssel, CHECK), bleibt der Stapel im Puffer und
        der Fehler wird gemeldet, statt alle Daten wegzuwerfen."""
        if not records:
            return
        try:
            return self._write_once(records)
        except Exception as e:
            if not _data_error(e) or time.time() < self._no_split_until:
                raise
            first = e
        n = len(records)
        stack = [(0, n)]
        done = written = 0     # records[:done] sind erledigt (Reihenfolge: immer die linke Hälfte zuerst)
        bad: list[str] = []
        err = None
        tries = -1             # der erste Durchlauf teilt nur (der ganze Stapel ist schon gescheitert)
        while stack:
            a, b = stack.pop()
            try:
                if tries >= 0:
                    if tries >= REJECT_TRIES:   # Aufwand begrenzen (jeder Fehlversuch verbindet neu)
                        err = first
                        break
                    self._write_once(records[a:b])
                    written += b - a
                    done = b
                    continue
                raise first
            except Exception as e:
                if not _data_error(e):
                    err = e            # z. B. Verbindung weg: Rest bleibt im Puffer
                    break
                if b - a == 1:
                    bad.append(f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}"[:300])
                    done = b
                else:
                    mid = (a + b) // 2
                    stack.append((mid, b))
                    stack.append((a, mid))
            finally:
                tries += 1
        if not written:   # nichts committet, nichts verworfen
            if err is None or err is first:
                self._no_split_until = time.time() + REJECT_PAUSE_S
            raise err or first
        if bad:
            self._rejected = [self._rejected[0] + len(bad), bad[-1]]
        if err is not None:
            raise PartialWrite(done, err)

    def _write_once(self, records):
        """Stapel in einer Transaktion schreiben, bei Fehler ist nichts davon gespeichert."""
        try:
            c = self._conn()
            cur = c.cursor()
            (self._write_wide if self.wide else self._write_rows)(cur, records)
            c.commit()
            cur.close()
        except Exception:
            self.close()  # beim nächsten Versuch neu verbinden
            raise

    supports_history = True
    #: SQL-Ausdruck: Sekunden seit 1970 (UTC) der Spalte zeit
    epoch_sql = ""

    def _hist_params(self, start, end):
        """Beginn und Ende als Zeit-Parameter für Leseabfragen."""
        return (self._ts(start * 1000), self._ts(end * 1000))

    def history(self, measurement, connection, fields, start, end, bucket_s, agg="mean"):
        """Verlauf je Feld, auf Raster von bucket_s verdichtet. agg: mean, max oder stats (Mittel, Min, Max,
        Anzahl)."""
        stats = agg == "stats"
        b = max(1, int(bucket_s))
        ph = self.paramstyle
        bucket = f"FLOOR({self.epoch_sql} / {b}) * {b}"
        t = self.table_for(measurement)
        t0, t1 = self._hist_params(start, end)

        def sel(col):
            if stats:
                return f"AVG({col}), MIN({col}), MAX({col}), COUNT({col})"
            return f"{'MAX' if agg == 'max' else 'AVG'}({col})"

        def row(ts, *v):
            r = [int(float(ts)) * 1000, float(v[0])]
            if stats:
                r += [float(v[1]), float(v[2]), int(v[3])]
            return r
        out = {f: [] for f in fields}
        c = self._conn()
        cur = c.cursor()
        try:
            self._read_session(cur)
            if not self.wide:
                fl = ",".join([ph] * len(fields))
                # measurement zuerst: Index (measurement, feld, zeit)
                cur.execute(f"SELECT feld, {bucket} AS t, {sel('wert_num')} FROM {self.q(t)} "
                            f"WHERE measurement = {ph} AND feld IN ({fl}) AND zeit >= {ph} AND zeit <= {ph} "
                            f"AND verbindung = {ph} AND wert_num IS NOT NULL "
                            f"GROUP BY feld, {bucket} ORDER BY 2", (measurement, *fields, t0, t1, connection))
                for feld, ts, *v in cur.fetchall():
                    out.setdefault(feld, []).append(row(ts, *v))
            else:
                # alle Felder in einer Abfrage; Textspalten auslassen (AVG darauf wäre ein Fehler)
                cols = self._existing_cols(cur, t)
                text = self._text_cols.get(t, set())
                use = [(f, cols[self.col_for(f)]) for f in dict.fromkeys(fields)
                       if self.col_for(f) in cols and self.col_for(f) not in text]
                if use:
                    width = 4 if stats else 1
                    nn = " OR ".join(f"{self.q(cn)} IS NOT NULL" for _, cn in use)
                    cur.execute(f"SELECT {bucket} AS t, {', '.join(sel(self.q(cn)) for _, cn in use)} FROM {self.q(t)} "
                                f"WHERE verbindung = {ph} AND zeit >= {ph} AND zeit <= {ph} AND ({nn}) "
                                f"GROUP BY {bucket} ORDER BY 1", (connection, t0, t1))
                    for ts, *vals in cur.fetchall():
                        for i, (f, _) in enumerate(use):
                            v = vals[i * width:(i + 1) * width]
                            if v[0] is not None:
                                out[f].append(row(ts, *v))
        finally:
            cur.close()
            c.rollback()
        return out

    #: erste Zeile einer sortierten Abfrage: (Präfix nach SELECT, Suffix am Ende)
    first_row = ("", " LIMIT 1")

    def extremes(self, measurement, connection, fields, start, end):
        """Je Feld Anzahl, Mittel, Min, Max und Zeitpunkt des ersten Min/Max (exakt, nur lesend).
        Erst eine Aggregat-Abfrage, dann je Extremwert die früheste Zeile über den Index (bricht beim ersten
        Treffer ab, auch wenn der Wert oft vorkommt)."""
        ph = self.paramstyle
        t = self.table_for(measurement)
        t0, t1 = self._hist_params(start, end)
        pre, suf = self.first_row
        out = {}
        c = self._conn()
        cur = c.cursor()

        def first(where, args):
            cur.execute(f"SELECT {pre}zeit FROM {self.q(t)} WHERE {where} ORDER BY zeit{suf}", args)
            r = cur.fetchone()
            cur.fetchall()
            return self._ms(r[0]) if r else None
        try:
            self._read_session(cur)
            if not self.wide:
                fl = ",".join([ph] * len(fields))
                w = f"measurement = {ph} AND feld IN ({fl}) AND zeit >= {ph} AND zeit <= {ph} AND verbindung = {ph}"
                cur.execute(f"SELECT feld, COUNT(wert_num), AVG(wert_num), MIN(wert_num), MAX(wert_num) FROM {self.q(t)} "
                            f"WHERE {w} AND wert_num IS NOT NULL GROUP BY feld",
                            (measurement, *fields, t0, t1, connection))
                for f, n, av, mn, mx in cur.fetchall():
                    if n:
                        out[f] = {"n": int(n), "mean": float(av), "min": float(mn), "max": float(mx)}
                w1 = f"measurement = {ph} AND feld = {ph} AND zeit >= {ph} AND zeit <= {ph} AND verbindung = {ph} AND wert_num = {ph}"
                for f, d in out.items():
                    self.check_deadline()
                    d["min_ms"] = first(w1, (measurement, f, t0, t1, connection, d["min"]))
                    d["max_ms"] = first(w1, (measurement, f, t0, t1, connection, d["max"]))
            else:
                cols = self._existing_cols(cur, t)
                for f in fields:
                    self.check_deadline()
                    cn = cols.get(self.col_for(f))
                    if not cn or cn.lower() in self._text_cols.get(t, set()):
                        continue
                    col = self.q(cn)
                    w = f"verbindung = {ph} AND zeit >= {ph} AND zeit <= {ph}"
                    cur.execute(f"SELECT COUNT({col}), AVG({col}), MIN({col}), MAX({col}) FROM {self.q(t)} WHERE {w}",
                                (connection, t0, t1))
                    n, av, mn, mx = cur.fetchone()
                    if not n:
                        continue
                    out[f] = {"n": int(n), "mean": float(av), "min": float(mn), "max": float(mx),
                              "min_ms": first(f"{w} AND {col} = {ph}", (connection, t0, t1, mn)),
                              "max_ms": first(f"{w} AND {col} = {ph}", (connection, t0, t1, mx))}
        finally:
            cur.close()
            c.rollback()
        return out

    def stored_fields(self, measurements, connection, start, end):
        """Zeilenformat: Felder mit Zahlenwerten dieser Verbindung je Tabelle; Spaltenformat: Spalten mit Werten.
        Gleiche Tabelle für mehrere Measurements (eine Tabelle für alles) wird nur einmal abgefragt."""
        ph = self.paramstyle
        t0, t1 = self._hist_params(start, end)
        tables: dict[str, list[str]] = {}
        for m in measurements:
            tables.setdefault(self.table_for(m), []).append(m)
        out = []
        c = self._conn()
        cur = c.cursor()
        try:
            self._read_session(cur)
            for t, ms in tables.items():
                self.check_deadline()
                try:
                    cols = self._existing_cols(cur, t)
                except Exception:   # Tabelle gibt es (noch) nicht
                    c.rollback()
                    self._read_session(cur)
                    continue
                if not self.wide:
                    ml = ",".join([ph] * len(ms))
                    cur.execute(f"SELECT measurement, feld, COUNT(wert_num), MAX(zeit) FROM {self.q(t)} "
                                f"WHERE measurement IN ({ml}) AND verbindung = {ph} AND zeit >= {ph} AND zeit <= {ph} "
                                f"GROUP BY measurement, feld ORDER BY measurement, feld", (*ms, connection, t0, t1))
                    for m, feld, n, last in cur.fetchall()[:5000]:
                        out.append({"measurement": m, "field": feld, "count": int(n or 0),
                                    "last_ms": self._ms(last), **({} if n else {"text": True})})
                else:
                    names = [cn for k, cn in cols.items() if k not in _RESERVED_COLS]
                    if not names:
                        continue
                    cur.execute(f"SELECT {', '.join(f'COUNT({self.q(cn)})' for cn in names)} FROM {self.q(t)} "
                                f"WHERE verbindung = {ph} AND zeit >= {ph} AND zeit <= {ph}", (connection, t0, t1))
                    counts = cur.fetchone() or ()
                    text = self._text_cols.get(t, set())
                    for cn, n in zip(names, counts):
                        if n:
                            out.append({"measurement": ms[0], "field": cn, "count": int(n),
                                        **({"text": True} if cn.lower() in text else {})})
        finally:
            cur.close()
            c.rollback()
        return out

    @staticmethod
    def _ms(v):
        """Spalte zeit (naiv UTC bzw. mit Zone) -> ms seit 1970."""
        if not isinstance(v, dt.datetime):
            return None
        if v.tzinfo is None:
            v = v.replace(tzinfo=dt.timezone.utc)
        return int(v.timestamp() * 1000)

    #: Höchstdauer einer Leseabfrage (Verlauf, Übersicht, gespeicherte Variablen) in Sekunden
    read_timeout_s = 30

    def _read_session(self, cur):
        """Sitzung für Leseabfragen; Datenbanken ohne Zeitgrenze an der Verbindung setzen sie hier."""
        self._prepare_session(cur)

    def _prepare_session(self, cur):
        """Einstellungen je Sitzung; nur nötig, wo die Datenbank Zeiten sonst umrechnet."""
        pass

    #: Abfrage der Datenbankgröße in Bytes (eine Zeile, eine Spalte)
    size_sql = ""

    def size(self):
        """Belegter Speicher der Datenbank. Fehlt das Recht dazu, kommt SizeUnavailable statt eines Fehlers."""
        c = self._conn()
        cur = c.cursor()
        try:
            self._read_session(cur)
            return self._size(cur)
        except SizeUnavailable:
            raise
        except Exception as e:
            if re.search(r"permission|denied|berechtigung", str(e), re.I):
                raise SizeUnavailable(NO_SIZE_RIGHT) from e
            raise
        finally:
            self.close()

    def _size(self, cur) -> dict:
        """Größe über size_sql; SQL Server überschreibt das, weil dort auch die Grenze bekannt ist."""
        cur.execute(self.size_sql)
        r = cur.fetchone()
        return {"used": int((r and r[0]) or 0)}

    def test(self):
        """Anmelden und Tabelle anlegen bzw. zählen. Bei Tabellen je Measurement entsteht noch nichts."""
        self.close()
        c = self._conn()
        cur = c.cursor()
        mode = ("Spaltenformat" if self.wide else "Zeilenformat")
        if self.split:
            cur.execute("SELECT 1")
            cur.fetchall()
            cur.close()
            c.rollback()
            self.close()
            ex = self.table_for("beispiel")
            return {"info": f"Verbindung OK. {mode}, eine Tabelle je Measurement (z. B. Measurement „beispiel“ → Tabelle "
                            f"{ex}); fehlende Tabellen werden beim ersten Schreiben angelegt."}
        cur.close()
        self._ensure_table(self.table)
        cur = c.cursor()
        cur.execute(f"SELECT COUNT(*) FROM {self.q(self.table)}")
        n = cur.fetchone()[0]
        cur.close()
        c.rollback()
        self.close()
        return {"info": f"Verbindung OK, {mode}, Tabelle '{self.table}' vorhanden ({n} Zeilen)"}


REJECT_TRIES = 200    # so viele Schreibversuche je Stapel beim Aufteilen nach einem abgelehnten Wert
REJECT_PAUSE_S = 60   # war kein Datensatz eines abgelehnten Stapels schreibbar: so lange nicht erneut aufteilen
BCP_RETRY_S = 600   # nach einem BCP-Fehler so lange per INSERT schreiben
BCP_MAX_ROW = 7000  # Bytes (UTF-16); größere Zeilen per INSERT


def _bcp_row_ok(row: tuple) -> bool:
    """Kann Bulk Copy die Zeile senden? Leere Texte und zu lange Zeilen gehen nur per INSERT."""
    size = 0
    for v in row:
        if isinstance(v, str):
            if not v:
                return False
            size += 2 * len(v)
        else:
            size += 8
    return size <= BCP_MAX_ROW


class _BcpFailed(Exception):
    """Bulk Copy nicht möglich (kein Verbindungsfehler) -> Stapel per executemany schreiben."""


# DB-Lib-Fehlernummern/Texte für Verbindungsabbruch, Zeitüberschreitung, tote Verbindung
_MSSQL_CONN_ERR = ("20003", "20004", "20006", "20009", "20017", "20047", "DBPROCESS is dead", "Unable to connect",
                   "connection failed", "timed out", "Read from the server failed", "Write to the server failed",
                   "Connection is closed", "Not connected")


# Fehler, bei denen die Datenbank einen Wert ablehnt (nicht Verbindung, Rechte oder Tabellenaufbau).
# pymssql meldet fast alles als OperationalError, daher dort nach Fehlernummer.
_DATA_ERR_CLASSES = {"DataError", "IntegrityError", "UnicodeEncodeError", "UnicodeError", "OverflowError"}
_DATA_CODES = {
    "pymssql": {220, 232, 241, 242, 245, 515, 547, 2601, 2627, 2628, 8114, 8115, 8152, 7339, 4815, 4816, 4819},
    # MariaDB/MySQL: Wertebereich, abgeschnitten, ungültiger Wert, zu lang, NULL, doppelt, Fremdschlüssel, CHECK
    "pymysql": {1048, 1062, 1264, 1265, 1292, 1366, 1406, 1452, 3819, 4025},
}


def _data_error(e: Exception) -> bool:
    """Hat die Datenbank die Daten abgelehnt (Typ, Länge)? Dann hilft kein neuer Versuch, der Stapel wird
    aufgeteilt."""
    if isinstance(e, _BcpFailed):
        return False
    for x in (e, e.__cause__):
        if x is None:
            continue
        if any(c.__name__ in _DATA_ERR_CLASSES for c in type(x).__mro__):
            return True
        a = getattr(x, "args", ())
        if a and isinstance(a[0], int) and a[0] in _DATA_CODES.get(type(x).__module__.split(".")[0], ()):
            return True
    return False


def _mssql_conn_error(e: Exception) -> bool:
    """Verbindung weg? Dann ist nicht Bulk Copy schuld."""
    if type(e).__name__ == "InterfaceError":   # pymssql: Verbindung geschlossen
        return True
    text = str(e)
    return any(k.lower() in text.lower() for k in _MSSQL_CONN_ERR)


def mssql_credentials(p: dict) -> dict:
    """Anmeldeparameter für pymssql, leer bei integrierter Windows-Anmeldung."""
    auth = p.get("auth") or "SQL-Server-Login"
    if auth.startswith("Windows (Konto"):
        return {}  # integrierte Windows-Anmeldung (SSPI) mit dem Konto, unter dem der Collector läuft
    return {"user": p.get("user") or "", "password": p.get("password") or ""}


def tls_mode(p: dict) -> str:
    mode = p.get("sslmode") or "prefer"
    if mode not in ("prefer", "require", "verify-full"):
        raise ValueError(f"SSL: unbekannte Einstellung „{mode}“")
    return mode


_FREETDS = {"lock": threading.Lock(), "sections": {}, "file": None}


def _freetds_server(p: dict, server: str) -> str:
    """Zertifikat und Servernamen prüft FreeTDS nur mit einem Eintrag in freetds.conf, pymssql hat dafür keinen Parameter.
    Der Eintrag bekommt einen erfundenen Namen: Liest FreeTDS die Datei nicht, schlägt die Verbindung fehl, statt
    ungeprüft zustande zu kommen."""
    import certifi
    ca = safe_path(p["ssl_ca"]) if p.get("ssl_ca") else certifi.where()
    host, _, instance = server.partition("\\")
    values = [("host", host), ("instance", instance) if instance else ("port", str(int(p.get("port") or 1433))),
              ("ca file", ca), ("check certificate hostname", "yes"), ("encryption", "require"), ("tds version", "auto")]
    if any(ord(c) < 32 for _, v in values for c in v):
        raise ValueError("Ungültiges Zeichen in Host, Instanzname oder Dateiname")
    text = "".join(f"\t{k} = {v}\n" for k, v in values)
    name = "dc" + hashlib.sha256(text.encode()).hexdigest()[:24]
    if instance:   # sonst hängt pymssql einen Port an, und FreeTDS sucht die Instanz nicht
        name += "\\" + instance
    with _FREETDS["lock"]:
        first = _FREETDS["file"] is None
        if first:
            # Einstellungen aus einer eigenen freetds.conf behalten, FreeTDS liest nur eine Datei
            own = os.environ.get("FREETDSCONF") or ""
            _FREETDS["base"] = ""
            if os.path.isfile(own):
                with open(own, encoding="utf-8", errors="replace") as f:
                    _FREETDS["base"] = f.read().rstrip("\n") + "\n"
            _FREETDS["file"] = os.path.join(tempfile.mkdtemp(prefix="dc-freetds-"), "freetds.conf")
        path = _FREETDS["file"]
        if name not in _FREETDS["sections"] or not os.path.isfile(path):
            _FREETDS["sections"][name] = text
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            with open(path + ".neu", "w", encoding="utf-8") as f:
                f.write(_FREETDS["base"] + "".join(f"[{n}]\n{t}" for n, t in _FREETDS["sections"].items()))
            os.replace(path + ".neu", path)
        if first:
            os.environ["FREETDSCONF"] = path
    return name


def mssql_connect(p: dict, **kw):
    """SQL Server verbinden (Ziel und Quelle)."""
    import pymssql
    mode = tls_mode(p)
    server = p["host"] + (f"\\{p['instance']}" if p.get("instance") else "")
    if not p.get("instance"):
        kw["port"] = str(int(p.get("port") or 1433))
    if mode != "prefer":
        kw["encryption"] = "require"
    if mode == "verify-full":
        server = _freetds_server(p, server)
    try:
        return pymssql.connect(server=server, database=p["database"], autocommit=False, **mssql_credentials(p), **kw)
    except pymssql.OperationalError as e:
        # FreeTDS nennt den Grund nicht, jeder TLS-Fehler heißt dort „connection failed“
        if mode == "verify-full" and "20002" in str(e) and "18456" not in str(e):
            raise pymssql.OperationalError(MSSQL_VERIFY.format(host=p["host"])) from e
        raise


MSSQL_VERIFY = ("SQL Server {host} nicht erreichbar oder sein Zertifikat ist nicht gültig: Es muss auf genau diesen Namen "
                "ausgestellt und von der eingetragenen CA (ohne Eintrag: von einer öffentlichen) unterschrieben sein")
MYSQL_CLEARTEXT = ("Der Server verlangt das Passwort im Klartext, sein Zertifikat wird aber nicht geprüft. Bitte SSL auf "
                   "„verify-full“ stellen (bei eigener CA mit CA-Datei) oder am Server eine andere Anmeldeart einstellen")


def mysql_connect(p: dict, **kw):
    """MariaDB/MySQL verbinden (Ziel und Quelle). Anmeldearten, die das Passwort selbst übertragen, gehen nur mit geprüftem
    Zertifikat, denn die Anmeldeart bestimmt der Server. Ausnahme ist caching_sha2_password: MySQL 8 verlangt damit nach
    jedem Neustart einmal die volle Anmeldung. Vor einem falschen Server schützt deshalb nur verify-full."""
    import ssl

    import pymysql
    mode = tls_mode(p)
    if mode != "prefer":   # prefer: PyMySQL verschlüsselt, wenn der Server es anbietet
        ctx = ssl.create_default_context(cafile=safe_path(p["ssl_ca"]) if p.get("ssl_ca") and mode == "verify-full" else None)
        ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)   # wie PyMySQL: ältere eigene CAs weiter annehmen
        if mode == "require":
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        kw["ssl"] = ctx
    connect = pymysql.connect
    if mode != "verify-full":
        class NoCleartext:
            def __init__(self, con):
                pass

            def authenticate(self, pkt):
                raise pymysql.err.OperationalError(MYSQL_CLEARTEXT)

        class Connection(pymysql.connections.Connection):
            def _request_authentication(self):
                # Nennt schon die Begrüßung diese Anmeldeart, schickt PyMySQL das Passwort, ohne auth_plugin_map zu fragen
                if self._auth_plugin_name in ("sha256_password", "mysql_clear_password", "dialog"):
                    raise pymysql.err.OperationalError(MYSQL_CLEARTEXT)
                super()._request_authentication()
        connect = Connection
        kw["auth_plugin_map"] = {n: NoCleartext for n in (b"mysql_clear_password", b"dialog", b"sha256_password")}
    return connect(host=p["host"], port=int(p.get("port") or 3306), user=p["user"], password=p.get("password") or "",
                           database=p["database"], autocommit=False, charset="utf8mb4", **kw)


SQL_DESC = ("Zeilenformat (eine Zeile pro Wert) oder Spaltenformat (eine Spalte pro Variable), "
            "in eine Tabelle oder eine Tabelle je Measurement. Fehlende Tabellen/Spalten werden automatisch angelegt.")


class MssqlTarget(SqlTarget):
    """Microsoft SQL Server. Schreibt per Bulk Copy (deutlich schneller) und weicht auf INSERT aus, wenn das
    nicht geht."""

    type_id = "mssql"
    first_row = ("TOP 1 ", "")
    label = "Microsoft SQL Server"
    description = SQL_DESC
    default_port = 1433
    num_type = "FLOAT"
    text_type = "NVARCHAR(1000)"
    unit_type = "NVARCHAR(16)"
    add_col = "ADD"
    fields_extra = [Field("instance", "Instanzname", help="Nur bei benannter Instanz ohne festen Port"),
                    Field("auth", "Anmeldung", "select", "SQL-Server-Login",
              options=["SQL-Server-Login", "Windows (Konto des Programms/Dienstes)", "Windows-Benutzer (DOMÄNE\\Benutzer)"],
              help="Windows: nur wenn der Collector unter Windows läuft. 'Konto des Dienstes' = integrierte Anmeldung ohne Passwort."),
                    *tls_fields()]

    schema_sql = "SCHEMA_NAME()"
    tags_group_sql = "CAST(tags AS NVARCHAR(4000))"

    def q(self, ident):
        return "[" + ident.replace("]", "]]") + "]"

    @staticmethod
    def _cut(s, n):
        """Text auf n Zeichen kürzen, so wie SQL Server zählt."""
        s = _clean(s)
        # NVARCHAR(n) zählt UTF-16-Einheiten: ein Emoji belegt zwei, s[:n] wäre zu lang und der Server
        # lehnte den ganzen Stapel ab (Ziel blockiert)
        if len(s) <= n // 2:
            return s
        b = s.encode("utf-16-le", "surrogatepass")
        if len(b) <= 2 * n:
            return s
        return b[:2 * n].decode("utf-16-le", "ignore")   # halbes Surrogatpaar am Ende fällt weg

    # --- Schreiben per Bulk Copy (BCP) ---
    # pymssql führt executemany Zeile für Zeile aus (ein Rundlauf je Zeile, ~300 Zeilen/s). bulk_copy
    # überträgt einen ganzen Stapel in einem Rutsch (Issue #59: ~16-mal schneller). Bei einem Fehler,
    # der kein Verbindungsfehler ist, wird der Stapel per executemany geschrieben und BCP pausiert.
    def __init__(self, params):
        super().__init__(params)
        self._colids: dict[str, dict[str, int]] = {}   # Tabelle -> {spalte_klein: column_id}
        self._bcp_pause_until = 0.0
        self._bcp = True                                # gilt für den laufenden write()

    def close(self):
        super().close()
        self._colids = {}

    def _column_ids(self, cur, t: str, names: list[str]) -> list[int]:
        """1-basierte Spaltenpositionen per Name aus sys.columns (je Tabelle gecacht). Nicht fest
        eintragen: Tabellen können vom Admin angelegt sein, einheit kam später per ALTER dazu."""
        ids = self._colids.get(t)
        if ids is None or any(n.lower() not in ids for n in names):
            cur.execute("SELECT name, column_id FROM sys.columns WHERE object_id = OBJECT_ID(%s)", (t,))
            ids = {str(n).lower(): int(i) for n, i in cur.fetchall()}
            self._colids[t] = ids
        missing = [n for n in names if n.lower() not in ids]
        if missing:
            raise _BcpFailed(f"Spalte(n) {', '.join(missing)} in Tabelle {t} nicht gefunden")
        return [ids[n.lower()] for n in names]

    def _insert(self, cur, t, names, rows):
        """Zeilen per Bulk Copy einfügen, Ausnahmen per INSERT in derselben Transaktion."""
        if not self._bcp or not rows:
            return super()._insert(cur, t, names, rows)
        bulk = getattr(self._conn(), "bulk_copy", None)
        if bulk is None:
            raise _BcpFailed("pymssql ohne bulk_copy")
        # Per INSERT in derselben Transaktion, damit BCP für den Rest nicht pausiert: Zeilen über ~8 KB kann BCP
        # (FreeTDS) nicht senden („oversized row“), und leere Texte kämen per BCP als NULL an (anders als INSERT,
        # in NOT-NULL-Spalten sogar ein Fehler)
        other = [r for r in rows if not _bcp_row_ok(r)]
        if other:
            super()._insert(cur, t, names, other)
            rows = [r for r in rows if _bcp_row_ok(r)]
            if not rows:
                return
        ids = self._column_ids(cur, t, names)
        try:
            # ein BCP-Batch je Aufruf (Commit/Rollback wie bisher in write); kein TABLOCK, weil Grafana/Verlauf
            # parallel lesen. CHECK_CONSTRAINTS/FIRE_TRIGGERS: verhält sich wie INSERT und braucht nur INSERT-Recht
            # (ohne die Hinweise verlangt SQL Server für Bulk-Inserts ALTER TABLE).
            bulk(self.q(t), rows, column_ids=ids, batch_size=len(rows), tablock=False,
                 check_constraints=True, fire_triggers=True)
        except Exception as e:
            if _mssql_conn_error(e):
                raise
            raise _BcpFailed(f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}"[:300]) from e

    def _write_once(self, records):
        """Erst mit Bulk Copy, bei Fehler derselbe Stapel noch einmal mit INSERT."""
        bcp_err = None
        if time.time() >= self._bcp_pause_until:
            self._bcp = True
            try:
                return super()._write_once(records)
            except _BcpFailed as e:
                # super()._write_once hat die Verbindung geschlossen -> nichts aus diesem Stapel ist committet
                bcp_err = e
        self._bcp = False
        try:
            super()._write_once(records)
        finally:
            self._bcp = True
        if bcp_err is not None:
            # Nur pausieren, wenn INSERT denselben Stapel schreiben konnte (BCP-eigenes Problem). Lehnt die
            # Datenbank auch den INSERT ab, lag es an den Daten: BCP bleibt für die nächsten Stapel an.
            self._bcp_pause_until = time.time() + BCP_RETRY_S
            if ("bcp", str(bcp_err)) not in self._warned:
                self._warned.add(("bcp", str(bcp_err)))
                log.warning("MSSQL: Bulk Copy fehlgeschlagen (%s) - schreibe per INSERT, neuer Versuch in %d min",
                            bcp_err, BCP_RETRY_S // 60)

    def _open(self):
        return mssql_connect(self.params, login_timeout=10, timeout=30)

    epoch_sql = "CAST(DATEDIFF_BIG(SECOND, '1970-01-01', zeit) AS FLOAT)"

    def _size(self, cur):
        """Belegte Seiten der Datendateien (ohne Protokoll). Grenze: Express Edition (10 GB, ab SQL Server 2025
        50 GB je Datenbank) oder die eingestellte Höchstgröße der Dateien."""
        cur.execute("SELECT size, max_size, FILEPROPERTY(name, 'SpaceUsed') FROM sys.database_files WHERE type = 0")
        files = cur.fetchall()
        if not files or any(u is None for _, _, u in files):
            raise SizeUnavailable(NO_SIZE_RIGHT)
        cur.execute("SELECT CAST(SERVERPROPERTY('EngineEdition') AS INT), "
                    "CAST(SERVERPROPERTY('ProductVersion') AS NVARCHAR(50))")
        edition, version = cur.fetchone()
        out = {"used": sum(int(u) for _, _, u in files) * 8192}
        limits = []
        if edition == 4:   # Express
            major = int(str(version or "0").split(".")[0] or 0)
            limits.append(((50 if major >= 17 else 10) * 1024 ** 3, "edition"))
        if all(m != -1 for _, m, _ in files):   # -1 = wächst unbegrenzt, 0 = wächst nicht
            limits.append((sum(int(m or s) for s, m, _ in files) * 8192, "files"))
        if limits:
            out["limit"], out["limit_kind"] = min(limits)
        return out

    def _create_sql(self, t):
        # INCLUDE: Der Verlauf kommt so allein aus dem Index. Ohne die beiden Spalten müsste SQL Server jede Zeile
        # einzeln nachschlagen und liest deshalb oft lieber die ganze Tabelle.
        return [f"""IF OBJECT_ID(N'{t}', N'U') IS NULL BEGIN
            CREATE TABLE [{t}] (
                id BIGINT IDENTITY(1,1) PRIMARY KEY,
                zeit DATETIME2(3) NOT NULL,
                measurement NVARCHAR(200) NOT NULL,
                verbindung NVARCHAR(200) NOT NULL,
                feld NVARCHAR(200) NOT NULL,
                wert_num FLOAT NULL,
                wert_text NVARCHAR(1000) NULL,
                tags NVARCHAR(MAX) NULL,
                einheit NVARCHAR(16) NULL);
            CREATE INDEX [ix_{t}_feld_zeit] ON [{t}] (measurement, feld, zeit) INCLUDE (verbindung, wert_num);
            CREATE INDEX [iz_{t}] ON [{t}] (zeit);
            END"""]

    def _create_wide_sql(self, t):
        return [f"""IF OBJECT_ID(N'{t}', N'U') IS NULL BEGIN
            CREATE TABLE [{t}] (
                id BIGINT IDENTITY(1,1) PRIMARY KEY,
                zeit DATETIME2(3) NOT NULL,
                verbindung NVARCHAR(200) NOT NULL,
                tags NVARCHAR(MAX) NULL);
            CREATE INDEX [ix_{t}_zeit] ON [{t}] (verbindung, zeit);
            CREATE INDEX [iz_{t}] ON [{t}] (zeit);
            END"""]


class MariaDbTarget(SqlTarget):
    """MariaDB und MySQL."""

    type_id = "mariadb"
    label = "MariaDB / MySQL"
    description = SQL_DESC
    default_port = 3306
    num_type = "DOUBLE"
    fields_extra = tls_fields()

    schema_sql = "DATABASE()"

    def q(self, ident):
        return "`" + ident.replace("`", "``") + "`"

    def _open(self):
        return mysql_connect(self.params, connect_timeout=10, read_timeout=30, write_timeout=30)

    epoch_sql = "UNIX_TIMESTAMP(zeit)"
    # zählt die Tabellen, die der Benutzer sehen darf
    size_sql = "SELECT SUM(data_length + index_length) FROM information_schema.tables WHERE table_schema = DATABASE()"

    def _prepare_session(self, cur):
        cur.execute("SET time_zone = '+00:00'")  # zeit ist UTC gespeichert

    def _create_sql(self, t):
        return [f"""CREATE TABLE IF NOT EXISTS `{t}` (
                id BIGINT AUTO_INCREMENT PRIMARY KEY,
                zeit DATETIME(3) NOT NULL,
                measurement VARCHAR(200) NOT NULL,
                verbindung VARCHAR(200) NOT NULL,
                feld VARCHAR(200) NOT NULL,
                wert_num DOUBLE NULL,
                wert_text VARCHAR(1000) NULL,
                tags TEXT NULL,
                einheit VARCHAR(16) NULL,
                INDEX ix_feld_zeit (measurement(100), feld(100), zeit),
                INDEX iz_zeit (zeit)
            ) CHARACTER SET utf8mb4"""]

    def _create_wide_sql(self, t):
        return [f"""CREATE TABLE IF NOT EXISTS `{t}` (
                id BIGINT AUTO_INCREMENT PRIMARY KEY,
                zeit DATETIME(3) NOT NULL,
                verbindung VARCHAR(200) NOT NULL,
                tags TEXT NULL,
                INDEX ix_zeit (verbindung(100), zeit),
                INDEX iz_zeit (zeit)
            ) CHARACTER SET utf8mb4"""]


def pg_connect(p: dict, timeout: int, **kw):
    """PostgreSQL verbinden (Ziel und Quelle). Ohne geprüftes Zertifikat kann sich jeder im Netz als Server ausgeben
    und das Passwort im Klartext verlangen, auch bei sslmode=require. Dann ist nur eine Anmeldung erlaubt, bei der es
    nicht übertragen wird (SCRAM, MD5, Kerberos, ohne Passwort)."""
    import psycopg
    mode = p.get("sslmode") or "prefer"
    if mode not in ("verify-ca", "verify-full"):
        kw["require_auth"] = "!password"
    if p.get("ssl_ca"):
        kw["sslrootcert"] = safe_path(p["ssl_ca"])
    try:
        return psycopg.connect(host=p["host"], port=int(p.get("port") or 5432), dbname=p["database"], user=p["user"],
                               password=p.get("password") or "", connect_timeout=timeout, sslmode=mode, **kw)
    except psycopg.OperationalError as e:
        if "cleartext password" in str(e) and "require_auth" in kw:
            raise psycopg.OperationalError(PG_CLEARTEXT) from e
        raise


@contextlib.contextmanager
def pg_limit(conn, seconds: float):
    """Verbindung nach Ablauf der Frist trennen. psycopg wartet ohne Ende auf einen Server, der nicht mehr antwortet, und
    statement_timeout setzt nur der Server selbst durch. conn: Funktion, die die aktuelle Verbindung liefert."""
    lock, done = threading.Lock(), [False]

    def cut():
        with lock:   # nicht mehr trennen, wenn die Abfrage gerade fertig wurde
            c = conn()
            if done[0] or c is None:
                return
            try:
                s = socket.fromfd(c.fileno(), socket.AF_INET, socket.SOCK_STREAM)
                try:
                    s.shutdown(socket.SHUT_RDWR)
                finally:
                    s.close()
            except Exception:
                pass
    t = threading.Timer(seconds, cut)
    t.daemon = True
    t.start()
    try:
        yield
    finally:
        with lock:
            done[0] = True
        t.cancel()


PG_CLEARTEXT = ("Der Server verlangt das Passwort im Klartext, sein Zertifikat wird aber nicht geprüft. Bitte SSL auf "
                "„verify-full“ oder „verify-ca“ stellen (mit CA-Datei) oder die Anmeldung am Server auf SCRAM umstellen "
                "(pg_hba.conf: scram-sha-256)")


PG_WRITE_S = 300   # ein Stapel; Anlegen von Tabellen und Indizes eingeschlossen


class PostgresTarget(SqlTarget):
    """PostgreSQL."""

    type_id = "postgres"
    label = "PostgreSQL"
    description = SQL_DESC
    default_port = 5432
    fields_extra = [Field("sslmode", "SSL", "select", "prefer", options=["disable", "prefer", "require", "verify-ca", "verify-full"],
                          help="verify-full = Zertifikat und Servername prüfen (empfohlen)"),
                    Field("ssl_ca", "CA-Zertifikat (Datei)", help="PEM-Datei im Datenordner, nur für verify-ca/verify-full mit eigener CA")]
    add_col = "ADD COLUMN IF NOT EXISTS"

    def q(self, ident):
        return '"' + ident.lower().replace('"', '""') + '"'   # wie bisher ohne Anführungszeichen: PostgreSQL legt klein an

    def _read_session(self, cur):
        # psycopg hat keine Abfrage-Zeitgrenze an der Verbindung (MSSQL/MariaDB: 30 s). Nur für Lesen, die
        # Verdichtung darf länger dauern; SET LOCAL gilt bis zum Rollback am Ende der Leseabfrage.
        super()._read_session(cur)
        cur.execute(f"SET LOCAL statement_timeout = {int(self.read_timeout_s * 1000)}")

    def _open(self):
        return pg_connect(self.params, 10)

    def _write_once(self, records):
        with pg_limit(lambda: self.conn, PG_WRITE_S):
            super()._write_once(records)

    def history(self, *a, **kw):
        with pg_limit(lambda: self.conn, self.read_timeout_s + 15):
            return super().history(*a, **kw)

    def extremes(self, *a, **kw):
        with pg_limit(lambda: self.conn, self.read_timeout_s + 15):
            return super().extremes(*a, **kw)

    def stored_fields(self, *a, **kw):
        with pg_limit(lambda: self.conn, 2 * self.read_timeout_s + 15):
            return super().stored_fields(*a, **kw)

    def size(self):
        with pg_limit(lambda: self.conn, self.read_timeout_s + 15):
            return super().size()

    def _ts(self, ts_ms):
        """Zeitpunkt mit Zeitzone, weil die Spalte TIMESTAMPTZ ist."""
        return dt.datetime.fromtimestamp(ts_ms / 1000, tz=dt.timezone.utc)

    epoch_sql = "EXTRACT(EPOCH FROM zeit)"
    size_sql = "SELECT pg_database_size(current_database())"

    def _create_sql(self, t):
        t = t.lower()
        return [f"""CREATE TABLE IF NOT EXISTS "{t}" (
                id BIGSERIAL PRIMARY KEY,
                zeit TIMESTAMPTZ NOT NULL,
                measurement VARCHAR(200) NOT NULL,
                verbindung VARCHAR(200) NOT NULL,
                feld VARCHAR(200) NOT NULL,
                wert_num DOUBLE PRECISION NULL,
                wert_text VARCHAR(1000) NULL,
                tags JSONB NULL,
                einheit VARCHAR(16) NULL)""",
                f'CREATE INDEX IF NOT EXISTS "ix_{t}_feld_zeit" ON "{t}" (measurement, feld, zeit)',
                f'CREATE INDEX IF NOT EXISTS "iz_{t}" ON "{t}" (zeit)']   # Aufbewahrung: Bereich nur nach zeit

    def _create_wide_sql(self, t):
        t = t.lower()
        return [f"""CREATE TABLE IF NOT EXISTS "{t}" (
                id BIGSERIAL PRIMARY KEY,
                zeit TIMESTAMPTZ NOT NULL,
                verbindung VARCHAR(200) NOT NULL,
                tags JSONB NULL)""",
                f'CREATE INDEX IF NOT EXISTS "ix_{t}_zeit" ON "{t}" (verbindung, zeit)',
                f'CREATE INDEX IF NOT EXISTS "iz_{t}" ON "{t}" (zeit)']


# MSSQL: Benutzer optional (Windows-Anmeldung)
MssqlTarget.fields = [Field(f.key, f.label + (" (bei SQL-Login)" if f.key in ("user", "password") else ""), f.type,
                            f.default, False if f.key == "user" else f.required, f.options, f.help)
                      for f in MssqlTarget.fields]

TARGET_TYPES: dict[str, type[Target]] = {c.type_id: c for c in (InfluxTarget, MssqlTarget, MariaDbTarget, PostgresTarget)}

# Aufbewahrung/Verdichtung (app/retention.py): gleiche Felder für alle Ziele, standardmäßig aus
from .retention import FIELDS as _RET_FIELDS  # noqa: E402
for _cls in TARGET_TYPES.values():
    _cls.fields = [*_cls.fields, *_RET_FIELDS]


# ============================================================ Worker/Manager
# Ein Schreibvorgang ohne Antwort gilt nach so vielen Sekunden als hängend, bei einer langsamen Datenbank erst nach dem
# Fünffachen der üblichen Dauer.
WRITE_HANG_S = 10.0

_FLUSH_LOCKS: dict[int, threading.Lock] = collections.defaultdict(threading.Lock)


class TargetWorker:
    """Schreib-Thread eines Ziels mit Puffer. Neue Werte kommen in den Speicher; ist die Datenbank länger
    weg, wandern sie auf die Festplatte und werden später der Reihe nach nachgeschrieben."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.id = cfg["id"]
        self.target = TARGET_TYPES[cfg["type"]](cfg["params"])
        self.buffer: collections.deque = collections.deque()
        self.lock = threading.Lock()
        self.status = {"ok": None, "last_error": None, "last_write": None, "written": 0, "dropped": 0}
        self.fail_since = None
        # Diagnose: (Zeit, Anzahl) der letzten 5 Minuten für Schreib-/Eingangsrate, Fehlerverlauf
        self._rate_out: collections.deque = collections.deque()
        self._rate_in: collections.deque = collections.deque()
        # Auslastung: Dauer der letzten Schreibvorgänge (ms) und Sekunden, die der Thread mit Schreiben verbrachte
        self._write_ms: collections.deque = collections.deque(maxlen=60)
        self._busy: collections.deque = collections.deque()
        self.errors: collections.deque = collections.deque(maxlen=20)
        bs = buffer_settings()
        self.max_mb = bs["max_mb"]
        try:
            self.disk = DiskQueue(os.path.join(buffer_dir(), f"ziel_{self.id}.db"), self.max_mb)
        except Exception as e:  # z. B. Datenträger schreibgeschützt -> nur Speicherpuffer
            log.error("[%s] Festplatten-Puffer nicht verfügbar: %s", cfg["name"], e)
            self.disk = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._disk_pause = 0.0        # bis dahin kein Versuch auf der Platte (zuletzt gescheitert)
        self._disk_err = None
        self._drop_log = [0, 0.0]     # noch nicht gemeldete verworfene Datensätze, Zeitpunkt der letzten Meldung
        self._writing: dict | None = None   # laufender Schreibvorgang: Beginn (mono), schon gemeldet (hung)
        self._watch_lock = threading.Lock()
        self._inflight = 0   # so viele Datensätze vom Anfang des Speicherpuffers schreibt _flush_once gerade
        self.thread = threading.Thread(target=self._run, name=f"target-{self.id}", daemon=True)
        self.thread.start()

    def add(self, records):
        """Wird aus den Verbindungs-Threads aufgerufen: nur in den Speicher, nie auf die Platte (Issue #59:
        ein put() je SPS-Zyklus aus vielen Threads bremste das Nachschreiben aus). Auf die Platte bündelt
        der Schreib-Thread (_spill_if_needed)."""
        _rate_add(self._rate_in, len(records))
        with self.lock:
            self.buffer.extend(records)
            n = len(self.buffer)
            spill = None
            if n > MEM_HARD_MAX and self._disk_usable():   # Schreib-Thread hängt (z. B. lange Zeitüberschreitung): Speicher schützen
                # den Stapel, den der Schreib-Thread gerade schreibt, im Speicher lassen (sonst doppelt/verloren)
                keep = self._inflight
                spill = [self.buffer[i] for i in range(keep, n)]
                for _ in range(n - keep):
                    self.buffer.pop()
            elif n > MEM_MAX * 10:   # Platte nicht nutzbar: nur Speicher, älteste verwerfen
                self._trim_memory()
        if spill:
            self._to_disk(spill)
        elif not self.fail_since and (n > MEM_MAX or (self.disk is not None and len(self.disk))):
            # nur wecken, solange das Ziel schreibt: bei einem Ausfall bleibt es beim 2-s-Takt, sonst gäbe es
            # je add() einen neuen Verbindungs-/Anmeldeversuch (Anmeldeflut, Kontosperre)
            self._wake.set()

    def _disk_usable(self) -> bool:
        """Festplatten-Puffer vorhanden und gerade nicht wegen eines Fehlers in Pause?"""
        return self.disk is not None and time.monotonic() >= self._disk_pause

    def _trim_memory(self):
        """Notfall ohne Platte (self.lock gehalten): älteste verwerfen, aber nicht den Stapel in Arbeit."""
        over = len(self.buffer) - MEM_MAX * 10
        if over <= 0:
            return
        self.buffer.rotate(-self._inflight)
        for _ in range(over):
            self.buffer.popleft()
        self.buffer.rotate(self._inflight)
        self._count_dropped(over, "Speicherpuffer voll")

    def _count_dropped(self, n: int, why: str):
        """Verworfene Datensätze zählen und höchstens einmal pro Minute melden."""
        self.status["dropped"] += n
        self._drop_log[0] += n
        if time.monotonic() - self._drop_log[1] >= 60 or not self._drop_log[1]:   # sonst je Runde eine Zeile
            msg = f"{why}: {self._drop_log[0]} älteste Datensätze verworfen"
            log.warning("[%s] %s", self.cfg["name"], msg, extra=diag.IN_LOG)
            eventlog.LOG.event("datenbank", self.id, self.cfg["name"], msg)
            self._drop_log = [0, time.monotonic()]

    def _to_disk(self, records):
        """Datensätze auf die Festplatte legen; geht das nicht, zurück in den Speicher an die richtige
        Stelle."""
        try:
            dropped = self.disk.put(records)
        except Exception as e:   # z. B. Datenträger voll: im Speicher behalten und später erneut versuchen
            if self._disk_err != str(e):
                self._disk_err = str(e)
                log.error("[%s] Festplatten-Puffer: %s – Werte bleiben vorerst im Speicher.", self.cfg["name"], e,
                          extra=diag.IN_LOG)
                self._note(f"Festplatten-Puffer: {e}"[:400], once=True)
            self._disk_pause = time.monotonic() + DISK_RETRY_S
            dropped = getattr(e, "dropped", 0)
            with self.lock:   # wieder an ihren Platz: vor alles, was inzwischen dazukam, hinter den Stapel in Arbeit
                self.buffer.rotate(-self._inflight)
                self.buffer.extendleft(reversed(records))
                self.buffer.rotate(self._inflight)
                self._trim_memory()
        else:
            self._disk_err = None
        if dropped:
            self._count_dropped(dropped, f"Puffer voll ({self.disk.limit_bytes() / 1048576:.0f} MB"
                                         + (", begrenzt durch den freien Speicherplatz)" if self.disk.disk_limited() else ")"))

    def _spill_if_needed(self):
        """Im Schreib-Thread: Speicher gebündelt auf die Platte, wenn dort schon etwas wartet (Reihenfolge
        wahren: Platte = älter, Speicher = neuer) oder der Speicherpuffer voll ist."""
        if not self._disk_usable() or not self.buffer:
            return
        if len(self.disk) or len(self.buffer) > MEM_MAX:
            self._spill_memory()

    def _spill_memory(self):
        """Den ganzen Speicherpuffer auf die Festplatte auslagern."""
        if self.disk is None:
            return
        with self.lock:
            recs = list(self.buffer)
            self.buffer.clear()
        if recs:
            self._to_disk(recs)

    def stop(self):
        self._stop.set()
        self._wake.set()

    def _run(self):
        """Alle 2 s oder auf Zuruf schreiben. Beim Beenden kommt der Rest noch in die Datenbank oder auf die
        Festplatte."""
        while True:
            self._wake.wait(2)
            self._wake.clear()
            if self._stop.is_set():
                break
            try:
                self.flush()
                if self.fail_since and time.time() - self.fail_since > SPILL_AFTER_S and self.buffer and self._disk_usable():
                    self._spill_memory()
            except Exception as e:  # noqa: BLE001 - der Schreib-Thread darf nie enden
                log.exception("[%s] Schreib-Thread: %s", self.cfg["name"], e)
        if getattr(self, "discard", False):  # Ziel gelöscht -> Puffer wegwerfen
            self.target.close()
            if self.disk is not None:
                self.disk.close()
                for suffix in ("", "-wal", "-shm"):
                    try:
                        os.remove(self.disk.path + suffix)
                    except OSError:
                        pass
            return
        try:
            self.flush()
        except Exception as e:  # noqa: BLE001 - der Rest muss trotzdem gesichert werden
            log.exception("[%s] Schreib-Thread: %s", self.cfg["name"], e)
        self._spill_memory()  # Rest sichern, damit nach einem Neustart nichts fehlt
        if self.buffer:
            log.error("[%s] %s Datensätze konnten beim Beenden nicht gesichert werden", self.cfg["name"], len(self.buffer))
        self.target.close()
        if self.disk is not None:
            self.disk.close()

    def flush(self):
        """Puffer schreiben, die ältesten Daten zuerst. Die Sperre je Ziel verhindert, dass beim Neuladen der
        alte und der neue Worker gleichzeitig schreiben."""
        with _FLUSH_LOCKS[self.id]:
            if self.disk is not None:
                self.disk.refresh()
            self._spill_if_needed()
            # erst die ältesten Daten von der Platte, dann den Speicher
            for _ in range(20):  # max. 20 Pakete pro Runde, damit Stop nicht hängt
                if not self._flush_once():
                    break
                if self._stop.is_set():
                    break

    def _flush_once(self) -> bool:
        """Einen Stapel schreiben und erst danach aus dem Puffer nehmen. True, wenn gleich weitergemacht
        werden kann."""
        from_disk = self.disk is not None and len(self.disk) > 0
        if from_disk:
            ids, batch = self.disk.peek(self.target.batch)
        else:
            with self.lock:
                batch = [self.buffer[i] for i in range(min(self.target.batch, len(self.buffer)))]
                self._inflight = len(batch)
        if not batch:
            return False
        t0 = time.monotonic()
        with self._watch_lock:
            self._writing = {"mono": t0, "hung": False}
        try:
            try:
                self.target.write(batch)
            finally:
                with self._watch_lock:   # danach ändert der Wächter den Zustand nicht mehr
                    self._writing = None
                took = time.monotonic() - t0
                _rate_add(self._busy, took)
            self._write_ms.append(took * 1000)
            ok = True
        except PartialWrite as e:
            # der Anfang des Stapels ist erledigt: aus dem Puffer nehmen, den Rest beim nächsten Versuch
            if from_disk:
                self.disk.remove_upto(ids[e.done - 1])
            with self.lock:
                if not from_disk:
                    for _ in range(min(e.done, len(self.buffer))):
                        self.buffer.popleft()
                self._inflight = 0
            n_rej = self._count_rejected()
            self.status["written"] += e.done - n_rej
            _rate_add(self._rate_out, e.done)
            c = e.cause
            msg = f"{type(c).__name__}: {str(c).splitlines()[0] if str(c) else ''}"[:400]
            if self.status.get("last_error") != msg:
                log.warning("[%s] Schreibfehler: %s", self.cfg["name"], msg, extra=diag.IN_LOG)
            self.status.update(ok=False, last_error=msg)
            self._note(msg)
            self.fail_since = self.fail_since or time.time()
            return False
        except DataRejected as e:
            ok = False
            msg = f"{len(batch)} Datensätze verworfen: {e}"[:400]
            log.error("[%s] %s", self.cfg["name"], msg, extra=diag.IN_LOG)
            self.status["dropped"] += len(batch)
            self.status.update(ok=False, last_error=msg)
            self._note(msg, once=True)
        except Exception as e:
            msg = f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}"[:400]
            if self.status.get("last_error") != msg:
                log.warning("[%s] Schreibfehler: %s", self.cfg["name"], msg, extra=diag.IN_LOG)
            self.status.update(ok=False, last_error=msg)
            self._note(msg)
            self.fail_since = self.fail_since or time.time()
            with self.lock:
                self._inflight = 0
            return False
        if from_disk:
            self.disk.remove_upto(ids[-1])
        else:
            with self.lock:   # zusammen mit _inflight, damit add() nicht dazwischen auslagert
                for _ in range(min(len(batch), len(self.buffer))):
                    self.buffer.popleft()
                self._inflight = 0
        if ok:
            n_rej = self._count_rejected()
            self.fail_since = None
            self.status["written"] += len(batch) - n_rej
            self.status.update(ok=True, last_error=None, last_write=time.time())
            eventlog.LOG.resolved("datenbank", self.id)
            _rate_add(self._rate_out, len(batch))
        return True

    def watch(self):
        """Jede Sekunde aus dem Wächter-Thread (collector.Manager): hängendes Schreiben gleich melden. Ohne das fiele eine
        Datenbank, die erst nach 30 s antwortet, nirgends auf, denn der Schreibvorgang gelingt ja am Ende."""
        with self._watch_lock:
            w = self._writing
            if not w or w["hung"] or self._stop.is_set():
                return
            ms = list(self._write_ms)
            limit = max(WRITE_HANG_S, 5 * statistics.median(ms) / 1000 if ms else 0)
            if time.monotonic() - w["mono"] <= limit:
                return
            w["hung"] = True
            msg = f"Schreiben hängt: seit mehr als {limit:.0f} s keine Antwort, neue Werte werden gepuffert"
            log.warning("[%s] %s", self.cfg["name"], msg, extra=diag.IN_LOG)
            self.status.update(ok=False, last_error=msg)
            self._note(msg)

    def _count_rejected(self) -> int:
        """Von der Datenbank abgelehnte Datensätze zählen und melden."""
        n_rej, why = self.target.take_rejected()
        if n_rej:
            msg = f"{n_rej} Datensätze von der Datenbank abgelehnt und verworfen: {why}"[:400]
            log.error("[%s] %s", self.cfg["name"], msg, extra=diag.IN_LOG)
            self.status["dropped"] += n_rej
            self._note(msg, once=True)
        return n_rej

    def _note(self, msg, once=False):
        """Fehler für die Diagnose und das dauerhafte Log merken; derselbe Fehler hintereinander wird nur gezählt.
        once: einmaliges Ereignis (Datensätze verworfen), sonst dauert der Fehler bis zum nächsten Schreiben an."""
        now = time.time()
        if once:
            eventlog.LOG.event("datenbank", self.id, self.cfg["name"], diag.redact(msg), level="error")
        elif not self._stop.is_set():
            eventlog.LOG.problem("datenbank", self.id, self.cfg["name"], diag.redact(msg))
        if self.errors and self.errors[-1]["msg"] == msg:
            self.errors[-1].update(last=now, count=self.errors[-1]["count"] + 1)
        else:
            self.errors.append({"ts": now, "last": now, "count": 1, "msg": msg, "level": "error"})

    def diag(self) -> dict:
        """Schreib- und Eingangsrate (Datensätze/min, Mittel über die letzten 5 min), Schreibdauer je Stapel
        (letzte 60), busy_pct = Anteil der Zeit, in der geschrieben wurde, und Fehlerverlauf."""
        ms = list(self._write_ms)
        return {"rate_out_min": _rate_per_min(self._rate_out), "rate_in_min": _rate_per_min(self._rate_in),
                "write_ms": round(ms[-1], 1) if ms else None, "write_ms_avg": round(sum(ms) / len(ms), 1) if ms else None,
                "write_ms_max": round(max(ms), 1) if ms else None,
                "busy_pct": round(min(100.0, _rate_per_min(self._busy, 4) / 60 * 100), 1),
                "errors": [dict(e) for e in list(self.errors)]}

    def snapshot(self):
        """Stand für Oberfläche und Überwachung."""
        with self.lock:
            mem = len(self.buffer)
        disk = len(self.disk) if self.disk is not None else 0
        used = self.disk.used_bytes() if self.disk is not None and disk else 0
        # Füllstand gegen das, was wirklich noch passt: der freie Speicherplatz kann enger sein als die Einstellung
        limit = self.disk.limit_bytes() if self.disk is not None else self.max_mb * 1048576
        return {**self.status, "buffered": mem + disk, "buffer_disk": disk,
                "buffer_mb": round(used / 1048576, 1), "buffer_max_mb": self.max_mb,
                "buffer_limit_mb": round(limit / 1048576, 1),
                "buffer_disk_limited": self.disk is not None and self.disk.disk_limited(),
                "buffer_pct": round(100 * used / max(1, limit), 1)}


RATE_WINDOW_S = 300
_RATE_LOCK = threading.Lock()


def _rate_add(dq: collections.deque, n: float):
    """Ereignis für eine Rate zählen, ältere als das Zeitfenster fallen weg."""
    now = time.time()
    with _RATE_LOCK:
        # pro Sekunde zusammenfassen, damit die Liste klein bleibt
        if dq and int(dq[-1][0]) == int(now):
            dq[-1] = (dq[-1][0], dq[-1][1] + n)
        else:
            dq.append((now, n))
        while dq and dq[0][0] < now - RATE_WINDOW_S:
            dq.popleft()


def _rate_per_min(dq: collections.deque, digits: int = 1) -> float:
    """Rate pro Minute über das Zeitfenster."""
    now = time.time()
    with _RATE_LOCK:
        items = [x for x in dq if x[0] >= now - RATE_WINDOW_S]
    if not items:
        return 0.0
    span = max(60.0, min(RATE_WINDOW_S, now - items[0][0]))  # junge Ziele nicht hochrechnen
    return round(sum(n for _, n in items) * 60 / span, digits)


class TargetManager:
    """Hält je aktivem Schreibziel einen Worker."""

    def __init__(self):
        self.workers: dict[int, TargetWorker] = {}
        self.lock = threading.Lock()

    def reload(self):
        """Worker an die gespeicherten Einstellungen anpassen. Nur geänderte werden neu gestartet; bei
        gelöschten Zielen verfällt der Puffer."""
        with self.lock:
            all_ids = {t["id"] for t in store.list_targets()}
            cfgs = {t["id"]: t for t in store.list_targets() if t["enabled"] and t["type"] in TARGET_TYPES}
            mb = buffer_settings()["max_mb"]
            for tid in list(self.workers):
                w = self.workers[tid]
                if tid not in cfgs or cfgs[tid] != w.cfg or w.max_mb != mb:
                    w.discard = tid not in all_ids
                    w.stop()
                    eventlog.LOG.end_source("datenbank", tid)
                    del self.workers[tid]
            for tid, cfg in cfgs.items():
                if tid not in self.workers:
                    self.workers[tid] = TargetWorker(cfg)

    def stop_all(self):
        with self.lock:
            for w in self.workers.values():
                w.stop()
            self.workers.clear()

    def dispatch(self, target_ids: list[int], records: list[dict]):
        """target_ids leer = in alle aktiven Ziele schreiben."""
        with self.lock:
            workers = [w for tid, w in self.workers.items() if not target_ids or tid in target_ids]
        for w in workers:
            w.add(records)

    def status(self):
        """Stand aller Ziele, auch der ausgeschalteten."""
        from . import usage
        out = {}
        for t in store.list_targets():
            w = self.workers.get(t["id"])
            out[t["id"]] = {"name": t["name"], "type": t["type"], "enabled": t["enabled"],
                            **(w.snapshot() if w else {"ok": None, "written": 0, "buffered": 0, "dropped": 0,
                                                       "buffer_pct": 0, "buffer_mb": 0, "buffer_disk_limited": False,
                                                       "last_error": None}),
                            "usage": usage.info(t)}
        return out

    def diagnostics(self) -> list[dict]:
        """Wie status(), dazu Raten, Schreibdauer und Fehlerverlauf."""
        st = self.status()
        out = []
        for tid, s in st.items():
            w = self.workers.get(tid)
            out.append({"id": tid, **s, **(w.diag() if w else {"rate_out_min": 0.0, "rate_in_min": 0.0, "write_ms": None,
                                                         "write_ms_avg": None, "write_ms_max": None, "busy_pct": 0.0,
                                                         "errors": []})})
        return out


targets = TargetManager()

# Interne Datenbank, InfluxDB 3 und TimescaleDB tragen sich beim Import selbst in TARGET_TYPES ein
from . import influx3, internal_db, timescale  # noqa: E402,F401
