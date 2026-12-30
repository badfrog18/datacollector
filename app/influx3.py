"""InfluxDB 3.x (Core und Enterprise) als Schreibziel.

InfluxDB 3 hat eine andere Schnittstelle als 2.x: Datenbank statt Organisation/Bucket, SQL statt Flux und kein
Löschen einzelner Werte. Geschrieben wird Line Protocol über /api/v3/write_lp, gelesen SQL über /api/v3/query_sql.
Das geht mit requests allein, der offizielle Client brächte pyarrow (über 100 MB) ins Image.

Datenmodell wie bei 2.x: Tabelle = Measurement, Tag connection plus eigene Tags, je Variable eine Spalte. Gleiche
Reihe und gleicher Zeitpunkt überschreiben sich, ein Stapel aus dem Puffer darf also zweimal kommen.

Grenzen von InfluxDB 3 Core, auf die der Code Rücksicht nimmt:
* Eine Abfrage darf höchstens 432 Parquet-Dateien lesen (rund 72 h). Längere Zeiträume werden in Abschnitten
  abgefragt und hier zusammengerechnet.
* Höchstens 500 Spalten je Tabelle, 2000 Tabellen und 5 Datenbanken. Was nicht mehr passt, lehnt der Server
  zeilenweise ab.
* Löschen geht nur über die Aufbewahrungsdauer der Datenbank, und die steht beim Anlegen fest.
"""
from __future__ import annotations

import json
import math
import re
import time

from . import targets as _targets
from .plugins.base import Field
from .targets import DataRejected, InfluxTarget, SizeUnavailable, Target, _bounded_lines, _clean

TYPE_ID = "influxdb3"
SELFTEST = "datacollector_selftest"
BODY_MAX = 5_000_000        # Bytes je Schreibanfrage; der Server nimmt ab Werk höchstens 10 MB
TEXT_MAX = 65_000           # längere Texte kürzen (Grenze von InfluxDB 2.x, hält auch BODY_MAX ein)
ANSWER_MAX = 32 * 1048576   # Antwort auf Schreiben, Anlegen und Ping; beim Schreiben nennt sie jede abgelehnte Zeile
ROWS_MAX = 1_000_000        # Zeilen je Antwort
READ_S = 30                 # Zeitgrenze je Leseabfrage …
CALL_S = 60                 # … und je Aufruf, wenn der Aufrufer keine Gesamtfrist setzt
FIELDS_PER_QUERY = 100
FIRST_SPAN_MS = 71 * 3600_000   # Abschnitt nach der ersten Ablehnung: knapp unter 432 Dateien zu je 10 min
MIN_SPAN_MS = 600_000
SPAN_VALID_S = 86400        # danach neu probieren, ob der Server längere Zeiträume zulässt

_DB_RX = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
#: URL -> (Abschnittslänge in ms, gemerkt um), damit nicht jeder Aufruf erneut in die Grenze läuft
_SPANS: dict[str, tuple[int, float]] = {}


class _FileLimit(Exception):
    """Die Abfrage träfe zu viele Parquet-Dateien (nur Core)."""


def _name(s) -> str:
    """Name für Line Protocol und SQL. Ein Backslash vor einem Trennzeichen oder am Ende ist in Line Protocol
    nicht darstellbar, Zeilenumbrüche ebenso wenig."""
    s = re.sub(r"[\r\n\t]", " ", _clean(str(s)))
    return re.sub(r"\\(?=[,= \\]|$)", "/", s)


def _table(measurement) -> str:
    """Tabellenname zum Measurement. Mit # am Anfang gälte die Zeile in Line Protocol als Kommentar."""
    n = _name(measurement)
    return "_" + n[1:] if n.startswith("#") else n


def _key(s: str) -> str:
    """Tag- oder Feldname bzw. Tag-Wert für Line Protocol maskieren."""
    return re.sub(r"([,= ])", r"\\\1", s)


def _field_value(v) -> str | None:
    """Feldwert in Line Protocol; None = nicht speichern (NaN, unendlich, leer). Zahlen immer als Float wie im
    Collector: Ein Wechsel zwischen Ganz- und Kommazahl würde sonst abgelehnt."""
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        try:
            f = float(v)
        except OverflowError:
            return None
        return repr(f) if math.isfinite(f) else None
    return '"' + _clean(str(v))[:TEXT_MAX].replace("\\", "\\\\").replace('"', '\\"') + '"'


def _ident(s: str) -> str:
    """Bezeichner für SQL."""
    return '"' + s.replace('"', '""') + '"'


def _message(text: str) -> str:
    """Lesbarer Text aus einer Fehlerantwort: JSON {"error": …} oder reiner Text."""
    try:
        text = json.loads(text)["error"]
    except (ValueError, KeyError, TypeError):
        pass
    lines = str(text).strip().splitlines()
    return lines[0][:300] if lines else ""


class Influx3Target(Target):
    type_id = TYPE_ID
    label = "InfluxDB 3.x (Core/Enterprise)"
    description = ("Tabelle = Verbindungsname, Tags = connection + eigene Tags, Spalten = Variablen. "
                   "InfluxDB 3 Core erlaubt höchstens 5 Datenbanken und 500 Spalten je Tabelle: Verbindungen mit mehr "
                   "Variablen auf mehrere Measurements aufteilen.")
    fields = [
        Field("url", "URL", required=True, help="z. B. http://192.168.178.60:8181"),
        Field("database", "Datenbank", required=True,
              help="Nur Buchstaben, Ziffern, _ und -. Fehlt sie, wird sie beim ersten Schreiben angelegt."),
        Field("token", "API-Token", "password"),
        Field("keep_days", "Werte behalten (Tage, 0 = unbegrenzt)", "number", 0,
              help="Gilt nur, wenn der Collector die Datenbank anlegt. InfluxDB 3 Core kann die Aufbewahrungsdauer "
                   "später nicht mehr ändern. Verdichten alter Werte ist mit InfluxDB 3 nicht möglich."),
        next(f for f in InfluxTarget.fields if f.key == "unit_tag"),
    ]
    supports_history = True
    supports_retention = False   # einzelne Werte lassen sich nicht löschen (app/retention.py)
    #: Der Server bestätigt erst mit dem nächsten WAL-Schreibvorgang (ab Werk 1 s): große Stapel statt vieler kleiner
    batch = 20_000

    def __init__(self, params):
        super().__init__(params)
        self._session = None
        self._db_ready = False

    # ------------------------------------------------------------ Einstellungen
    @staticmethod
    def _keep_days(params) -> int:
        v = params.get("keep_days")
        try:
            f = float(v or 0)
        except (TypeError, ValueError):
            raise ValueError(f"Ungültige Anzahl Tage: {v}")
        if not math.isfinite(f) or f < 0 or f > 36500 or f != int(f):
            raise ValueError(f"Ungültige Anzahl Tage: {v}")
        return int(f)

    @classmethod
    def validate(cls, params: dict):
        """Eingaben vor dem Speichern prüfen (ValueError mit Text für die Oberfläche)."""
        if not re.match(r"https?://[^/\s]", str(params.get("url") or "").strip(), re.I):
            raise ValueError("Die URL muss mit http:// oder https:// beginnen")
        if not _DB_RX.fullmatch(str(params.get("database") or "").strip()):
            raise ValueError("Datenbankname nur aus Buchstaben, Ziffern, _ und -, beginnend mit Buchstabe oder Ziffer")
        cls._keep_days(params)
        if params.get("ret_enabled"):
            raise ValueError("InfluxDB 3 kann einzelne Werte nicht löschen, daher ist keine Verdichtung möglich")

    @property
    def _url(self) -> str:
        return str(self.params.get("url") or "").strip().rstrip("/")

    @property
    def _db(self) -> str:
        return str(self.params.get("database") or "").strip()

    # --------------------------------------------------------------- Verbindung
    def _request(self, method, path, timeout=READ_S, **kw):
        """HTTP-Anfrage auf einer wiederverwendeten Verbindung. Weiterleitungen werden nicht befolgt, damit der
        Token nur an die eingetragene Adresse geht."""
        import requests
        if self._session is None:
            self._session = requests.Session()
            self._session.trust_env = False   # wie der InfluxDB-2-Client: kein Proxy, keine .netrc
            token = str(self.params.get("token") or "").strip()
            if token:
                self._session.headers["Authorization"] = f"Bearer {token}"
        return self._session.request(method, self._url + path, timeout=(10, timeout), allow_redirects=False, **kw)

    def _call(self, method, path, timeout=READ_S, **kw) -> tuple[int, dict, str]:
        """Anfrage mit kurzer Antwort -> (Status, Kopfzeilen, Text). Die Grenzen für Zeit und Menge gelten für die
        ganze Antwort: Eine endlose (falsche Adresse, fremder Server) füllte sonst den Speicher des Collectors."""
        r = self._request(method, path, timeout, stream=True, headers={"Accept-Encoding": "identity"}, **kw)
        end = time.monotonic() + timeout
        body = bytearray()
        try:
            while block := r.raw.read1(65536, decode_content=False):
                body += block
                if len(body) > ANSWER_MAX:
                    raise ValueError("Antwort bei InfluxDB ist zu groß oder hat ein falsches Format")
                if time.monotonic() > end:
                    raise TimeoutError("Zeitüberschreitung bei InfluxDB")
        except BaseException:
            r.close()
            raise
        # vollständig gelesen: urllib3 hat die Verbindung schon für die nächste Anfrage freigegeben
        return r.status_code, r.headers, body.decode("utf-8", "replace")

    def close(self):
        s, self._session = self._session, None
        if s is not None:
            try:
                s.close()
            except Exception:
                pass

    # ------------------------------------------------------------------ Schreiben
    def _ensure_db(self):
        """Datenbank mit Aufbewahrungsdauer anlegen. Ohne Vorgabe legt sie der Server beim Schreiben selbst an."""
        if self._db_ready:
            return
        days = self._keep_days(self.params)
        if days:
            code, _, text = self._call("POST", "/api/v3/configure/database",
                                       json={"db": self._db, "retention_period": f"{days}d"})
            # 409 = gibt es schon; 401/403 = Token ohne Verwaltungsrecht (Enterprise), dann entscheidet das Schreiben
            if code >= 300 and code not in (401, 403, 409):
                raise RuntimeError(f"({code}) {_message(text)}")
        self._db_ready = True

    def _lines(self, records) -> list[tuple[str, list[tuple[str, str]], str, list[int]]]:
        """Datensätze gleicher Reihe und Zeit zu einer Zeile zusammenfassen:
        [(Anfang, [(Feld, Wert)], Zeit, Nummern der Datensätze)]"""
        unit_tag = bool(self.params.get("unit_tag"))
        rows: dict[tuple, tuple[dict, list[int]]] = {}
        for i, r in enumerate(records):
            tags = dict(r.get("tags") or {})
            if unit_tag and r.get("unit"):
                tags.setdefault("unit", r["unit"])   # eigener Tag „unit“ hat Vorrang
            head = re.sub(r"([, ])", r"\\\1", _table(r["measurement"]))
            for k, v in sorted(tags.items()):
                k, v = _name(k), _name(v)
                if k and v:                          # leere Tag-Werte lehnt der Server ab
                    head += f",{_key(k)}={_key(v)}"
            vals = {_key(_name(k)): val for k, v in r["fields"].items() if (val := _field_value(v)) is not None}
            if vals:
                fields, nums = rows.setdefault((head, int(r["ts_ms"])), ({}, []))
                fields.update(vals)
                nums.append(i)
        return [(head, list(f.items()), str(ts), nums) for (head, ts), (f, nums) in rows.items()]

    def _send(self, lines) -> dict[int, str]:
        """Zeilen schreiben -> {Index der abgelehnten Zeile: Meldung}. Gültige Zeilen speichert der Server auch dann,
        wenn er andere ablehnt."""
        bad: dict[int, str] = {}
        start, size, part = 0, 0, []

        def post():
            code, _, text = self._call("POST", "/api/v3/write_lp", data=b"\n".join(part),
                                       params={"db": self._db, "precision": "millisecond", "accept_partial": "true"})
            if code < 300:
                return
            if code == 413 and len(part) == 1:   # eine Zeile allein zu groß: erneut senden hilft nie
                bad[start] = _message(text) or "Zeile zu groß"
                return
            try:
                data = json.loads(text).get("data")
            except (ValueError, AttributeError):
                data = None
            if code not in (400, 422) or not isinstance(data, list) or not data:
                # kein Fehler einzelner Zeilen (Token, Zahl der Datenbanken, Server überlastet): Daten behalten
                raise RuntimeError(f"({code}) {_message(text)}")
            for d in data:
                bad[start + int(d["line_number"]) - 1] = str(d.get("error_message"))[:300]
        for i, (head, fields, ts, _) in enumerate(lines):
            b = f"{head} {','.join(f'{k}={v}' for k, v in fields)} {ts}".encode("utf-8")
            if part and size + len(b) > BODY_MAX:
                post()
                start, size, part = i, 0, []
            part.append(b)
            size += len(b) + 1
        if part:
            post()
        return bad

    def write(self, records):
        """Stapel schreiben. Lehnt der Server eine Zeile wegen eines Feldes ab (Typ gewechselt, zu viele Spalten),
        kommen ihre Felder einzeln noch einmal, damit nur das betroffene verloren geht."""
        lines = self._lines(records)
        if not lines:
            return
        try:
            self._ensure_db()
            bad = self._send(lines)
            if bad:
                single = [(h, [f], ts, nums) for i in bad for h, fs, ts, nums in [lines[i]] for f in fs]
                again = self._send(single) if any(len(lines[i][1]) > 1 for i in bad) else dict(enumerate(bad.values()))
                if len(lines) == len(bad) and len(again) == len(single):
                    raise DataRejected(next(iter(again.values())))
                if again:
                    lost: set[int] = set()
                    names: dict[int, set[str]] = {}   # je Datensatz nur einmal umwandeln, er kann Tausende Felder haben
                    for j in again:
                        _, [(k, _v)], _, nums = single[j]
                        for n in nums:
                            if n not in names:
                                names[n] = {_key(_name(f)) for f in records[n]["fields"]}
                            if k in names[n]:
                                lost.add(n)
                    self._rejected = [len(lost), next(iter(again.values()))]
        except DataRejected:
            raise
        except Exception:
            self.close()   # beim nächsten Versuch neu verbinden
            raise

    # ------------------------------------------------------------------- Lesen
    def _until(self) -> float:
        """Bis wann ein Aufruf fertig sein muss (time.monotonic())."""
        return self.deadline if self.deadline is not None else time.monotonic() + CALL_S

    def _sql(self, q: str, params: dict | None = None, until: float | None = None) -> list[dict]:
        """SQL-Abfrage ausführen. Werte gehören in params, Bezeichner durch _ident()."""
        import requests
        limit = min(getattr(self, "read_timeout_s", READ_S), (until or math.inf) - time.monotonic())
        late = TimeoutError("Abfrage der InfluxDB dauerte zu lange – Zeitraum oder Variablen eingrenzen")
        if limit <= 0:
            raise late
        end = time.monotonic() + limit
        try:
            with self._request("POST", "/api/v3/query_sql", timeout=limit, stream=True,
                               headers={"Accept-Encoding": "identity"},
                               json={"db": self._db, "q": q, "format": "jsonl", "params": params or {}}) as r:
                body = []
                for ln in _bounded_lines(r.raw, end, "der Abfrage"):
                    if ln.strip():
                        body.append(ln)
                        if len(body) > ROWS_MAX:   # jede Zeile wird ein Objekt, viel größer als ihre Bytes
                            raise ValueError("Antwort der InfluxDB hat zu viele Zeilen – Zeitraum oder Variablen eingrenzen")
                if r.status_code != 200:
                    text = b"\n".join(body).decode("utf-8", "replace")
                    if "file limit" in text:
                        raise _FileLimit(_message(text))
                    if r.status_code == 404 and "database not found" in text:
                        return []   # noch nichts geschrieben
                    raise RuntimeError(f"({r.status_code}) {_message(text)}")
        except requests.Timeout:
            raise late from None
        return [json.loads(ln) for ln in body]

    def _spans(self, t0: int, t1: int, run):
        """run(a, b) für den Zeitraum t0..t1 (ms, einschließlich) aufrufen, bei InfluxDB 3 Core in so kurzen
        Abschnitten, dass keiner an der Dateigrenze scheitert."""
        hit = _SPANS.get(self._url)
        span = hit[0] if hit and time.time() - hit[1] < SPAN_VALID_S else None
        a = t0
        while a <= t1:
            b = t1 if span is None else min(t1, a + span - 1)
            self.check_deadline()
            try:
                run(a, b)
            except _FileLimit as e:
                if b - a <= MIN_SPAN_MS:
                    raise RuntimeError(str(e)) from None
                span = max(MIN_SPAN_MS, min(FIRST_SPAN_MS, (b - a) // 2))
                _SPANS[self._url] = (span, time.time())
                continue
            a = b + 1

    def _columns(self, table: str, until) -> dict[str, str]:
        """{Spalte: "num" | "bool" | "text" | "tag"} einer Tabelle; leer, wenn es sie nicht gibt."""
        out = {}
        for r in self._sql("SELECT column_name, data_type FROM information_schema.columns "
                           "WHERE table_schema = 'iox' AND table_name = $t", {"t": table}, until):
            dt = str(r["data_type"])
            if r["column_name"] != "time":
                out[r["column_name"]] = ("tag" if dt.startswith("Dictionary") else "bool" if dt == "Boolean" else
                                         "num" if dt.startswith(("Float", "Int", "UInt")) else "text")
        return out

    def _numeric(self, measurement, fields, until) -> tuple[str, list[list[tuple[str, str]]]]:
        """(Tabelle, Gruppen aus (Feld, SQL-Ausdruck als Kommazahl)). Text fällt weg, Bool wird 0/1."""
        table = _table(measurement)
        cols = self._columns(table, until)
        num = []
        if cols.get("connection") == "tag":          # sonst fremde Tabelle ohne Werte des Collectors
            for f in dict.fromkeys(fields):
                c = _name(f)
                if cols.get(c) == "bool":
                    num.append((f, f"CAST(CAST({_ident(c)} AS INT) AS DOUBLE)"))
                elif cols.get(c) == "num":
                    num.append((f, f"CAST({_ident(c)} AS DOUBLE)"))
        return table, [num[i:i + FIELDS_PER_QUERY] for i in range(0, len(num), FIELDS_PER_QUERY)]

    @staticmethod
    def _where(a: int, b: int) -> str:
        return (f"\"connection\" = $c AND time >= to_timestamp_millis({int(a)}) "
                f"AND time < to_timestamp_millis({int(b) + 1})")

    def history(self, measurement, connection, fields, start, end, bucket_s, agg="mean"):
        """Verlauf je Feld, auf Raster von bucket_s verdichtet. agg: mean, max oder stats (Mittel, Min, Max,
        Anzahl). Abgefragt werden Summe und Anzahl, damit sich Abschnitte exakt zusammenrechnen lassen."""
        until = self._until()
        every = max(1, int(bucket_s))
        table, groups = self._numeric(measurement, fields, until)
        acc: dict[str, dict[int, list]] = {f: {} for f in fields}   # feld -> {ts: [summe, anzahl, min, max]}
        for group in groups:
            sel = ", ".join(f"sum({x}) AS s{i}, count({x}) AS n{i}, min({x}) AS a{i}, max({x}) AS b{i}"
                            for i, (_, x) in enumerate(group))

            def run(a, b):
                for r in self._sql(f"SELECT CAST(date_bin(INTERVAL '{every} seconds', time) AS BIGINT) / 1000000 AS t, {sel} "
                                   f"FROM {_ident(table)} WHERE {self._where(a, b)} GROUP BY 1",
                                   {"c": _name(connection)}, until):
                    for i, (f, _) in enumerate(group):
                        n = r.get(f"n{i}")
                        if not n:
                            continue
                        s, lo, hi = float(r[f"s{i}"]), float(r[f"a{i}"]), float(r[f"b{i}"])
                        old = acc[f].get(int(r["t"]))
                        acc[f][int(r["t"])] = [s, n, lo, hi] if old is None else [old[0] + s, old[1] + n,
                                                                                 min(old[2], lo), max(old[3], hi)]
            self._spans(int(start * 1000), int(end * 1000), run)
        if agg == "stats":
            return {f: [[t, s / n, lo, hi, n] for t, (s, n, lo, hi) in sorted(d.items())] for f, d in acc.items()}
        return {f: [[t, hi if agg == "max" else s / n] for t, (s, n, _, hi) in sorted(d.items())] for f, d in acc.items()}

    def extremes(self, measurement, connection, fields, start, end):
        """Exakte Kennwerte je Feld mit dem ersten Zeitpunkt von Minimum und Maximum."""
        until = self._until()
        table, groups = self._numeric(measurement, fields, until)
        acc: dict[str, dict] = {}
        for group in groups:
            sel = ", ".join(f"sum({x}) AS s{i}, count({x}) AS n{i}, "
                            f"min({x}) AS a{i}, CAST(first_value(time ORDER BY {x}, time) FILTER (WHERE {x} IS NOT NULL) AS BIGINT) AS ta{i}, "
                            f"max({x}) AS b{i}, CAST(first_value(time ORDER BY {x} DESC, time) FILTER (WHERE {x} IS NOT NULL) AS BIGINT) AS tb{i}"
                            for i, (_, x) in enumerate(group))

            def run(a, b):
                for r in self._sql(f"SELECT {sel} FROM {_ident(table)} WHERE {self._where(a, b)}",
                                   {"c": _name(connection)}, until):
                    for i, (f, _) in enumerate(group):
                        n = r.get(f"n{i}")
                        if not n:
                            continue
                        lo, hi = float(r[f"a{i}"]), float(r[f"b{i}"])
                        d = acc.setdefault(f, {"n": 0, "sum": 0.0, "min": math.inf, "max": -math.inf})
                        d["n"] += n
                        d["sum"] += float(r[f"s{i}"])
                        # Abschnitte laufen vorwärts: bei Gleichstand bleibt der frühere Zeitpunkt
                        if lo < d["min"]:
                            d.update(min=lo, min_ms=int(r[f"ta{i}"]) // 1_000_000)
                        if hi > d["max"]:
                            d.update(max=hi, max_ms=int(r[f"tb{i}"]) // 1_000_000)
            self._spans(int(start * 1000), int(end * 1000), run)
        for d in acc.values():
            d["mean"] = d.pop("sum") / d["n"]
        return acc

    def stored_fields(self, measurements, connection, start, end):
        """Spalten mit Werten dieser Verbindung im Zeitraum; reine Textspalten sind mit text markiert."""
        until = self._until()
        out = []
        for m in dict.fromkeys(measurements):
            cols = self._columns(_table(m), until)
            if cols.get("connection") != "tag":
                continue
            names = sorted(c for c, t in cols.items() if t != "tag")
            for i in range(0, len(names), FIELDS_PER_QUERY):
                part = names[i:i + FIELDS_PER_QUERY]
                sel = ", ".join(f"count({_ident(c)}) AS n{j}, CAST(max(time) FILTER (WHERE {_ident(c)} IS NOT NULL) "
                                f"AS BIGINT) AS t{j}" for j, c in enumerate(part))
                acc: dict[str, list[int]] = {}

                def run(a, b):
                    for r in self._sql(f"SELECT {sel} FROM {_ident(_table(m))} WHERE {self._where(a, b)}",
                                       {"c": _name(connection)}, until):
                        for j, c in enumerate(part):
                            if n := r.get(f"n{j}"):
                                acc[c] = [acc.get(c, [0])[0] + n, int(r[f"t{j}"]) // 1_000_000]
                self._spans(int(start * 1000), int(end * 1000), run)
                for c, (n, last) in acc.items():
                    text = cols[c] == "text"
                    out.append({"measurement": m, "field": c, "count": 0 if text else n, "last_ms": last,
                                **({"text": True} if text else {})})
        return out[:5000]

    def size(self):
        """Größe der Parquet-Dateien. Die jüngsten Werte liegen noch im WAL und zählen nicht mit."""
        try:
            r = self._sql("SELECT sum(size_bytes) AS b FROM system.parquet_files")
        except RuntimeError as e:
            if str(e).startswith(("(401)", "(403)")):
                raise SizeUnavailable("Der InfluxDB-Token darf die Datenbank nicht lesen, daher ist die Größe nicht abrufbar")
            raise
        return {"used": int((r[0].get("b") if r else 0) or 0)}

    # ------------------------------------------------------------------- Test
    def test(self):
        """Prüft der Reihe nach Erreichbarkeit, Version, Token, Schreib- und Leserecht."""
        self.validate(self.params)
        code, head, text = self._call("GET", "/ping", timeout=10)
        old = head.get("X-Influxdb-Version", "").lstrip("v")
        if old[:2] in ("1.", "2."):
            raise RuntimeError(f"Unter dieser Adresse läuft InfluxDB {old}. Bitte den Typ „InfluxDB 2.x“ wählen.")
        token = str(self.params.get("token") or "").strip()
        if code == 401:
            hint = f"Token: {len(token)} Zeichen" if token else "Token ist leer"
            raise RuntimeError(f"Token wird abgelehnt (401). {hint}. Token vollständig kopiert? "
                               "Gehört er zu dieser InfluxDB?")
        try:
            info = json.loads(text)
            version = f"{info['product_name'].removeprefix('InfluxDB ')} {info['version']}"
        except (ValueError, KeyError, TypeError, AttributeError):
            raise RuntimeError(f"Unter dieser Adresse antwortet keine InfluxDB 3 (HTTP {code})") from None
        self._ensure_db()
        try:
            bad = self._send([(SELFTEST, [("ok", "1.0")], str(int(time.time() * 1000)), [0])])
        except RuntimeError as e:
            raise RuntimeError(f"Schreiben abgelehnt: {e}") from None
        if bad:
            raise RuntimeError(f"Schreiben abgelehnt: {bad[0]}")
        self._columns(SELFTEST, None)   # Leserecht für den Verlauf
        return {"info": f"InfluxDB {version}, Testpunkt in '{SELFTEST}' geschrieben"}


def _register():
    """Hinter InfluxDB 2.x in TARGET_TYPES eintragen (gleiches dict-Objekt, das andere Module importiert haben)."""
    old = dict(_targets.TARGET_TYPES)
    _targets.TARGET_TYPES.clear()
    for k, cls in old.items():
        _targets.TARGET_TYPES[k] = cls
        if k == InfluxTarget.type_id:
            _targets.TARGET_TYPES[TYPE_ID] = Influx3Target


_register()
