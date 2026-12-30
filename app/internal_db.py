"""Interne Datenbank: Messwerte in einer SQLite-Datei neben der Konfiguration (Standard /data/messwerte.db).

Für den Einstieg ohne eigenen Datenbankserver und für kleine bis mittlere Anlagen. Verlauf, Verbrauch,
Übersicht (API/MCP), Berichte und Aufbewahrung/Verdichtung funktionieren wie bei den anderen Zielen.

Speicherformat (kompakt, ca. 25–30 Byte je Wert statt ~110 im SQL-Zeilenformat):
    serien(id, measurement, verbindung, feld, tags, einheit)      eine Zeile je Zeitreihe
    werte(sid, zeit, num, txt)  PRIMARY KEY (sid, zeit), WITHOUT ROWID; zeit = ms seit 1970 (UTC)
Ein erneut geschriebener Wert (gleiche Reihe, gleicher Zeitpunkt, z. B. nach Neustart aus dem Puffer)
ersetzt den alten, statt doppelt zu landen.

Damit die Platte nicht vollläuft, hat die Datei eine Höchstgröße (Standard 1024 MB). Wird sie erreicht,
löscht das Ziel die ältesten Werte, bis wieder 10 % frei sind, und meldet das im Protokoll. Dasselbe gilt,
wenn der freie Platz auf dem Datenträger die Reserve erreicht (diskqueue.disk_space): dort liegt auch collector.db.
"""
from __future__ import annotations

import dataclasses
import json
import logging
import math
import os
import re
import sqlite3
import threading
import time

from . import store
from .diskqueue import disk_space
from .plugins.base import Field
from . import targets as _targets
from .targets import Target, _clean as _clean_text

log = logging.getLogger(__name__)

TYPE_ID = "sqlite"
DEFAULT_FILE = "messwerte.db"
DEFAULT_MAX_MB = 1024
MIN_MAX_MB = 50
TEXT_LEN = 1000
UNIT_LEN = 16
BUSY_MS = 30_000          # so lange wartet ein Schreiber, wenn gerade ein anderer schreibt (Verdichtung)
TRIM_EVERY_S = 60         # Größe höchstens so oft prüfen
TRIM_TO = 0.9             # nach dem Kürzen so viel der Höchstgröße belegt
KEEP_NEWEST_MS = 3600_000  # die letzte Stunde wird nie wegen der Größe gelöscht
TRIM_RES_MS = 60_000      # so genau wird der Schnittpunkt beim Kürzen gesucht
TRIM_ROW_BYTES = 1000     # Annahme für den ersten Schritt (Text); danach zählt, was wirklich frei wurde

#: Aufbewahrung ab Werk (bei Neuinstallation bereits bestätigt, siehe seed())
RETENTION_DEFAULTS = {"ret_enabled": True, "ret_raw_days": 30, "ret_step": "5 min", "ret_hour_days": 365,
                      "ret_delete_days": 0}
_FILE_RX = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,60}\.(db|sqlite|sqlite3)")
_WIN_DEVICE = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])", re.I)   # unter Windows Geräte, auch mit Endung

SCHEMA = """
CREATE TABLE IF NOT EXISTS serien (
    id INTEGER PRIMARY KEY,
    measurement TEXT NOT NULL,
    verbindung TEXT NOT NULL,
    feld TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '{}',
    einheit TEXT,
    UNIQUE (measurement, verbindung, feld, tags)
);
CREATE TABLE IF NOT EXISTS werte (
    sid INTEGER NOT NULL,
    zeit INTEGER NOT NULL,
    num REAL,
    txt TEXT,
    PRIMARY KEY (sid, zeit)
) WITHOUT ROWID;
"""


def _tags_json(tags: dict) -> str:
    """Tags als JSON mit fester Reihenfolge, damit gleiche Tags auch dieselbe Reihe ergeben."""
    return _clean_text(json.dumps(tags, ensure_ascii=False, sort_keys=True))


def file_owner(params: dict, except_id: int | None = None) -> dict | None:
    """Anderes Ziel, das schon dieselbe Datei verwendet (ohne Groß-/Kleinschreibung wie unter Windows)."""
    def name(p):
        return str((p or {}).get("file") or DEFAULT_FILE).strip().lower()
    return next((t for t in store.list_targets()
                 if t["type"] == TYPE_ID and t["id"] != except_id and name(t["params"]) == name(params)), None)


def _clean(s) -> str:
    """Steuerzeichen aus Namen und Texten entfernen, einzelne Surrogate ersetzen (SQLite lehnt sie ab)."""
    return _clean_text("".join(ch for ch in str(s) if ch >= " " or ch in "\t\n"))


def _val(v):
    """(Zahl, Text); (None, None) = nicht speichern (NaN/unendlich/None)."""
    if v is None:
        return None, None
    if isinstance(v, bool):
        return (1.0 if v else 0.0), None
    if isinstance(v, (int, float)):
        try:
            f = float(v)
        except OverflowError:
            return None, None
        return (f if math.isfinite(f) else None), None
    return None, _clean(v)[:TEXT_LEN]


class SqliteTarget(Target):
    """Schreibziel „Interne Datenbank“. Schreiben läuft über eine dauerhafte Verbindung, jede Leseabfrage
    öffnet eine eigene, schreibgeschützte."""

    type_id = TYPE_ID
    label = "Interne Datenbank (SQLite)"
    description = ("Speichert die Messwerte in einer Datei neben der Konfiguration, ohne eigenen Datenbankserver. "
                   "Für den Einstieg und kleine bis mittlere Anlagen; für viele Variablen im Sekundentakt über "
                   "Jahre besser InfluxDB, PostgreSQL oder SQL Server.")
    fields = [
        Field("file", "Dateiname", default=DEFAULT_FILE,
              help="Datei im Datenordner des Collectors (neben collector.db), z. B. messwerte.db"),
        Field("max_mb", "Höchstgröße (MB)", "number", DEFAULT_MAX_MB,
              help="Ist die Datei so groß, werden die ältesten Werte gelöscht. 0 = unbegrenzt (nicht empfohlen)."),
    ]
    supports_history = True
    read_timeout_s = 30

    def __init__(self, params):
        super().__init__(params)
        self.conn: sqlite3.Connection | None = None
        self._sids: dict[tuple, tuple[int, str | None]] = {}
        self._lock = threading.RLock()
        self._next_trim = 0.0
        self.trimmed: str | None = None   # letzte Meldung „Höchstgröße erreicht“

    # ------------------------------------------------------------ Einstellungen
    @staticmethod
    def validate(params: dict):
        f = str(params.get("file") or DEFAULT_FILE).strip()
        if not _FILE_RX.fullmatch(f):
            raise ValueError("Dateiname nur aus Buchstaben, Ziffern, _ . - und mit Endung .db, .sqlite oder .sqlite3")
        if _WIN_DEVICE.fullmatch(f.split(".", 1)[0]):
            raise ValueError(f"Der Dateiname {f} ist unter Windows reserviert")
        if f.lower() == os.path.basename(store.DB_PATH).lower() or f.lower() == "collector.db":
            raise ValueError("Die Konfigurationsdatei kann nicht als Messwert-Datenbank verwendet werden")
        mb = SqliteTarget._max_mb_of(params)
        if mb and mb < MIN_MAX_MB:
            raise ValueError(f"Höchstgröße mindestens {MIN_MAX_MB} MB (oder 0 = unbegrenzt)")

    @staticmethod
    def _max_mb_of(params) -> float:
        """Eingestellte Höchstgröße in MB, 0 = unbegrenzt. ValueError bei ungültiger Eingabe."""
        v = params.get("max_mb")
        if v is None or v == "":
            return float(DEFAULT_MAX_MB)
        try:
            f = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"Ungültige Höchstgröße: {v}")
        if not math.isfinite(f) or f < 0 or f > 10_000_000:
            raise ValueError(f"Ungültige Höchstgröße: {v}")
        return f

    @property
    def path(self) -> str:
        """Pfad der Datei. validate() lässt nur Namen im Datenordner zu, keine Pfade."""
        self.validate(self.params)
        f = str(self.params.get("file") or DEFAULT_FILE).strip()
        return os.path.join(os.path.dirname(os.path.abspath(store.DB_PATH)), f)

    @property
    def max_bytes(self) -> int:
        return int(self._max_mb_of(self.params) * 1048576)

    # --------------------------------------------------------------- Verbindung
    def _open(self, create=True) -> sqlite3.Connection | None:
        """Datei öffnen; create=False: fehlt sie, None (Lesen legt nichts an)."""
        p = self.path
        new = not os.path.exists(p)
        if new and not create:
            return None
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        c = sqlite3.connect(p, timeout=BUSY_MS / 1000, check_same_thread=False, isolation_level=None)
        try:
            if new:
                c.execute("PRAGMA auto_vacuum=INCREMENTAL")   # gelöschte Seiten zurückgeben (vor dem ersten CREATE)
            c.execute(f"PRAGMA busy_timeout={BUSY_MS}")
            try:
                if str(c.execute("PRAGMA journal_mode=WAL").fetchone()[0]).lower() == "wal":
                    c.execute("PRAGMA synchronous=NORMAL")
            except sqlite3.Error as e:   # z. B. Netzlaufwerk: dann klassisches Journal
                log.warning("Interne Datenbank: WAL nicht möglich: %s", e)
            if create:
                c.executescript(SCHEMA)
            elif not c.execute("SELECT 1 FROM sqlite_master WHERE name='werte'").fetchone():
                c.close()
                return None
        except Exception:
            c.close()
            raise
        if new and os.name == "posix":
            try:
                os.chmod(p, 0o600)
            except OSError:
                pass
        return c

    def _conn(self) -> sqlite3.Connection:
        """Schreibverbindung, beim ersten Zugriff geöffnet."""
        if self.conn is None:
            self.conn = self._open(create=True)
            self._sids = {}
        return self.conn

    def close(self):
        with self._lock:
            if self.conn is not None:
                try:
                    self.conn.close()
                except Exception:
                    pass
                self.conn = None
            self._sids = {}

    # ------------------------------------------------------------------ Schreiben
    def _sid(self, c, meas, verb, feld, tags, unit) -> int:
        key = (meas, verb, feld, tags)
        hit = self._sids.get(key)
        if hit is None:
            c.execute("INSERT OR IGNORE INTO serien(measurement, verbindung, feld, tags, einheit) VALUES(?,?,?,?,?)",
                      (*key, unit))
            sid, old = c.execute("SELECT id, einheit FROM serien WHERE measurement=? AND verbindung=? AND feld=? "
                                 "AND tags=?", key).fetchone()
            hit = (sid, old)
        sid, old = hit
        if unit and unit != old:
            c.execute("UPDATE serien SET einheit=? WHERE id=?", (unit, sid))
        self._sids[key] = (sid, unit or old)
        return sid

    def write(self, records):
        """Stapel in einer Transaktion schreiben. Derselbe Zeitpunkt einer Reihe wird ersetzt, ein Stapel aus
        dem Puffer darf also ruhig zweimal kommen."""
        if not records:
            return
        with self._lock:
            try:
                c = self._conn()
                c.execute("BEGIN IMMEDIATE")
                rows = []
                for r in records:
                    tags = dict(r.get("tags") or {})
                    verb = _clean(tags.pop("connection", ""))[:200]
                    tj = _tags_json(tags)
                    meas = _clean(r["measurement"])[:200]
                    unit = _clean(r.get("unit") or "")[:UNIT_LEN] or None
                    ts = int(r["ts_ms"])
                    for feld, v in r["fields"].items():
                        num, txt = _val(v)
                        if num is None and txt is None:
                            continue
                        rows.append((self._sid(c, meas, verb, _clean(feld)[:200], tj, unit), ts, num, txt))
                c.executemany("INSERT OR REPLACE INTO werte(sid, zeit, num, txt) VALUES(?,?,?,?)", rows)
                c.execute("COMMIT")
            except Exception:
                self.close()   # Transaktion verwerfen, Reihen-Cache neu aufbauen; der Worker puffert
                raise
            if time.monotonic() >= self._next_trim:
                self._next_trim = time.monotonic() + TRIM_EVERY_S
                try:
                    self.trim()
                except sqlite3.Error as e:
                    log.warning("Interne Datenbank: Größenprüfung fehlgeschlagen: %s", e)

    # ------------------------------------------------------------- Größe
    @staticmethod
    def used_bytes(c) -> int:
        pc = c.execute("PRAGMA page_count").fetchone()[0]
        fl = c.execute("PRAGMA freelist_count").fetchone()[0]
        ps = c.execute("PRAGMA page_size").fetchone()[0]
        return (pc - fl) * ps

    def _limit(self, c) -> tuple[int, bool]:
        """(wirksame Grenze in Byte, durch den Datenträger bestimmt?); 0 = keine Grenze. Vom Datenträger zählt die
        vorhandene Datei plus der freie Platz ohne Reserve. Nie weniger als die Datei: Belegen andere Programme den
        Platz, bleibt sie gleich groß, statt dass nach und nach der ganze Verlauf gelöscht wird."""
        limit = self.max_bytes
        sp = disk_space(os.path.dirname(self.path))
        if sp is None:
            return limit, False
        file = 0 if c is None else (c.execute("PRAGMA page_count").fetchone()[0]
                                    * c.execute("PRAGMA page_size").fetchone()[0])
        disk = file + max(0, sp[0] - sp[1])
        return (limit, False) if limit and limit <= disk else (disk, True)

    def size(self):
        """Belegter Platz und Grenze (Höchstgröße oder freier Speicherplatz) für die Auslastungsanzeige."""
        c = self._open(create=False)
        try:
            limit, by_disk = self._limit(c)
            return {"used": 0 if c is None else self.used_bytes(c), "limit": limit or None,
                    "limit_kind": "disk" if by_disk else "max_size" if limit else None}
        finally:
            if c is not None:
                c.close()

    @staticmethod
    def _sid_list(c) -> list[int]:
        return [r[0] for r in c.execute("SELECT id FROM serien")]

    @classmethod
    def _bounds(cls, c) -> tuple[int | None, int | None]:
        """Ältester und jüngster Zeitpunkt über alle Reihen (je Reihe über den Primärschlüssel)."""
        lo = hi = None
        for sid in cls._sid_list(c):
            a, b = c.execute("SELECT MIN(zeit), MAX(zeit) FROM werte WHERE sid=?", (sid,)).fetchone()
            if a is not None:
                lo = a if lo is None else min(lo, a)
                hi = b if hi is None else max(hi, b)
        return lo, hi

    @classmethod
    def delete_before(cls, c, cut_ms: int) -> int:
        """Alle Werte vor cut_ms löschen (je Reihe über den Primärschlüssel, kurze Transaktionen)."""
        n = 0
        for sid in cls._sid_list(c):
            c.execute("BEGIN IMMEDIATE")
            try:
                n += c.execute("DELETE FROM werte WHERE sid=? AND zeit<?", (sid, int(cut_ms))).rowcount or 0
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                raise
        return n

    @staticmethod
    def vacuum(c):
        """Freie Seiten an das Dateisystem zurückgeben. Fehler sind unkritisch, der Platz wird sonst später
        wiederverwendet."""
        try:
            c.execute("PRAGMA incremental_vacuum").fetchall()
        except sqlite3.Error:
            pass

    @classmethod
    def _cut_for(cls, c, end_ms: int, rows: int) -> int | None:
        """Zeitpunkt (höchstens end_ms), vor dem etwa `rows` Werte liegen; None = vor end_ms liegt nichts.
        Gesucht wird nach Menge, nicht nach Zeitspanne: Einzelne Werte mit falscher Uhrzeit (1970, Zukunft)
        verschieben den Schnitt nicht. Die Zählung bricht bei `rows` ab, liest also nie die ganze Datei."""
        sids = cls._sid_list(c)
        lo, _ = cls._bounds(c)
        if lo is None or lo >= end_ms:
            return None

        def count(a, b, cap):
            """Werte im Bereich zählen, aber nur bis cap: Genauer muss es nicht sein, und Zählen kostet Zeit."""
            n = 0
            for sid in sids:
                n += c.execute("SELECT COUNT(*) FROM (SELECT 1 FROM werte WHERE sid=? AND zeit>=? AND zeit<? LIMIT ?)",
                               (sid, a, b, cap - n + 1)).fetchone()[0]
                if n > cap:
                    break
            return n
        if count(lo, end_ms, rows) <= rows:
            return end_ms
        a, b, n = lo, end_ms, 0          # vor a liegen n <= rows Werte, vor b mehr als rows
        while b - a > TRIM_RES_MS:
            m = (a + b) // 2
            k = count(a, m, rows - n)
            if n + k <= rows:
                a, n = m, n + k
            else:
                b = m
        return a if n else b

    def trim(self) -> int:
        """Grenze (Höchstgröße bzw. Datenträger) einhalten: älteste Werte löschen, bis höchstens 90 % belegt sind."""
        c = self._conn()
        limit, by_disk = self._limit(c)
        start = used = self.used_bytes(c)
        if not limit or used < limit or (used == limit and not by_disk):
            return 0
        _, hi = self._bounds(c)
        if hi is None:
            return 0
        now = int(time.time() * 1000)
        end = min(hi, now) - KEEP_NEWEST_MS   # Werte aus der Zukunft (Uhr war falsch) zählen nicht als „jüngste“
        goal = limit * TRIM_TO
        n, cut, per = 0, None, 0.0            # per: höchste bisher beobachtete Zahl frei gewordener Byte je Wert
        first = rows = max(1, int((used - goal) / TRIM_ROW_BYTES))
        while used > goal:
            at = self._cut_for(c, end, rows)
            d = self.delete_before(c, at) if at is not None else 0
            if not d:
                break
            n, cut = n + d, at
            before, used = used, self.used_bytes(c)
            # nächster Schritt: was nach der bisher frei gewordenen Menge je Wert noch fehlt, höchstens doppelt so viel
            per = max(per, (before - used) / d, (start - used) / n)
            want = (used - goal) / per if per > 0 else math.inf
            rows = int(max(first, min(want, rows * 2)))
        if not by_disk:
            self.vacuum(c)   # bei knappem Datenträger bleiben die freien Seiten in der Datei für neue Werte
        why = ("Der freie Speicherplatz auf dem Datenträger ist bis auf die Reserve belegt" if by_disk else
               f"Höchstgröße {self._max_mb_of(self.params):.0f} MB erreicht")
        if n:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(max(0, cut) / 1000))
            msg = f"{why}: {n} Werte vor {when} gelöscht. "
            msg += "Speicherplatz schaffen " if by_disk else "Höchstgröße erhöhen "
            msg += "oder Aufbewahrung kürzer einstellen."
        else:
            msg = f"{why}, es gibt aber keine Werte, die älter als eine Stunde sind."
        if hi > now + 86400_000:
            msg += " Die Datei enthält Werte mit einem Zeitpunkt in der Zukunft (Systemuhr war falsch gestellt?)."
        if n or msg != self.trimmed:
            log.warning("Interne Datenbank %s: %s", os.path.basename(self.path), msg)
        self.trimmed = msg
        return n

    # ------------------------------------------------------------------- Lesen
    def _reader(self):
        """Eigene Verbindung für eine Leseabfrage, nur lesend und mit Zeitgrenze (wie statement_timeout)."""
        c = self._open(create=False)
        if c is None:
            return None
        c.execute("PRAGMA query_only=1")
        limit = time.monotonic() + self.read_timeout_s
        if self.deadline is not None:
            limit = min(limit, self.deadline)
        c.set_progress_handler(lambda: 1 if time.monotonic() > limit else 0, 20_000)
        return c

    def _run_read(self, fn, empty):
        """Leseabfrage auf eigener Verbindung ausführen; wird sie von der Zeitgrenze abgebrochen, kommt
        TimeoutError. Ohne Datei: empty."""
        c = self._reader()
        if c is None:
            return empty
        try:
            return fn(c)
        except sqlite3.OperationalError as e:
            if "interrupt" in str(e).lower():
                raise TimeoutError("Abfrage der internen Datenbank dauerte zu lange – Zeitraum oder Variablen "
                                   "eingrenzen") from None
            raise
        finally:
            c.close()

    @staticmethod
    def _series(c, measurement, connection, fields) -> dict[str, list[int]]:
        """feld -> [sid, ...] (mehrere bei unterschiedlichen Tags)."""
        out: dict[str, list[int]] = {}
        fl = list(dict.fromkeys(fields))
        for i in range(0, len(fl), 500):
            part = fl[i:i + 500]
            for sid, feld in c.execute(f"SELECT id, feld FROM serien WHERE measurement=? AND verbindung=? "
                                       f"AND feld IN ({','.join('?' * len(part))})",
                                       (measurement, connection, *part)):
                out.setdefault(feld, []).append(sid)
        return out

    def history(self, measurement, connection, fields, start, end, bucket_s, agg="mean"):
        """Verlauf je Feld, auf Raster von bucket_s verdichtet. agg: mean, max, min oder stats (Mittel, Min,
        Max, Anzahl)."""
        bms = max(1, int(bucket_s)) * 1000
        t0, t1 = int(start * 1000), int(end * 1000)
        stats = agg == "stats"
        fn = {"max": "MAX(num)", "min": "MIN(num)"}.get(agg, "AVG(num)")
        sel = "AVG(num), MIN(num), MAX(num), COUNT(num)" if stats else fn

        def q(c):
            out = {f: [] for f in fields}
            for feld, sids in self._series(c, measurement, connection, fields).items():
                self.check_deadline()
                rows = c.execute(f"SELECT (zeit / {bms}) * {bms} AS t, {sel} FROM werte "
                                 f"WHERE sid IN ({','.join('?' * len(sids))}) AND zeit >= ? AND zeit <= ? "
                                 f"AND num IS NOT NULL GROUP BY t ORDER BY t", (*sids, t0, t1)).fetchall()
                out[feld] = [[int(t), float(v[0]), float(v[1]), float(v[2]), int(v[3])] if stats
                             else [int(t), float(v[0])] for t, *v in rows]
            return out
        return self._run_read(q, {f: [] for f in fields})

    def extremes(self, measurement, connection, fields, start, end):
        """Exakte Kennwerte je Feld mit dem ersten Zeitpunkt von Minimum und Maximum."""
        t0, t1 = int(start * 1000), int(end * 1000)

        def q(c):
            out = {}
            for feld, sids in self._series(c, measurement, connection, fields).items():
                self.check_deadline()
                ins = ",".join("?" * len(sids))
                w = f"sid IN ({ins}) AND zeit >= ? AND zeit <= ?"
                n, av, mn, mx = c.execute(f"SELECT COUNT(num), AVG(num), MIN(num), MAX(num) FROM werte "
                                          f"WHERE {w} AND num IS NOT NULL", (*sids, t0, t1)).fetchone()
                if not n:
                    continue

                def first(v):
                    r = c.execute(f"SELECT MIN(zeit) FROM werte WHERE {w} AND num = ?", (*sids, t0, t1, v)).fetchone()
                    return int(r[0]) if r and r[0] is not None else None
                out[feld] = {"n": int(n), "mean": float(av), "min": float(mn), "max": float(mx),
                             "min_ms": first(mn), "max_ms": first(mx)}
            return out
        return self._run_read(q, {})

    def stored_fields(self, measurements, connection, start, end):
        """Felder mit Werten im Zeitraum; reine Textfelder sind mit text markiert."""
        t0, t1 = int(start * 1000), int(end * 1000)
        ms = list(dict.fromkeys(measurements))

        def q(c):
            out = []
            if not ms:
                return out
            series = c.execute(f"SELECT id, measurement, feld FROM serien WHERE verbindung=? "
                               f"AND measurement IN ({','.join('?' * len(ms))}) ORDER BY measurement, feld",
                               (connection, *ms)).fetchall()
            agg: dict[tuple, list] = {}
            for sid, m, feld in series:
                self.check_deadline()
                n, cnt, last = c.execute("SELECT COUNT(*), COUNT(num), MAX(zeit) FROM werte WHERE sid=? "
                                         "AND zeit >= ? AND zeit <= ?", (sid, t0, t1)).fetchone()
                if not n:
                    continue
                a = agg.setdefault((m, feld), [0, None])
                a[0] += cnt
                a[1] = last if a[1] is None else max(a[1], last)
            for (m, feld), (cnt, last) in list(agg.items())[:5000]:
                out.append({"measurement": m, "field": feld, "count": int(cnt), "last_ms": int(last),
                            **({} if cnt else {"text": True})})
            return out
        return self._run_read(q, [])

    # ------------------------------------------------------------------- Test
    def test(self):
        self.close()
        c = self._conn()
        try:
            used = self.used_bytes(c)
            n = c.execute("SELECT COUNT(*) FROM serien").fetchone()[0]
            lo, _ = self._bounds(c)
        finally:
            self.close()
        lim = self._max_mb_of(self.params)
        since = f", Werte seit {time.strftime('%Y-%m-%d', time.localtime(lo / 1000))}" if lo is not None else ""
        return {"info": f"Datei {self.path}: {used / 1048576:.1f} MB belegt"
                        f"{f' von {lim:.0f} MB' if lim else ''}, {n} Zeitreihen{since}"}

    # ------------------------------------------------------- Aufbewahrung
    def retention_backend(self, tid):
        return SqliteBackend(self, tid)


class SqliteBackend:
    """Aufbewahrung/Verdichtung (app/retention.py) für die interne Datenbank. Eine „Einheit“ = die Datei.
    Je Reihe und Abschnitt eine Transaktion (Löschen + verdichtet neu schreiben), damit der Schreib-Thread
    nie lange warten muss."""

    def __init__(self, tgt: SqliteTarget, tid):
        self.t = tgt
        self.tid = tid
        self.c = tgt._open(create=True)

    def close(self):
        try:
            self.c.close()
        except Exception:
            pass

    def recover(self):
        """Nichts nachzuholen: Verdichtet wird in einer Transaktion."""
        pass

    def units(self):
        """Alles liegt in einer Datei, daher nur eine Einheit."""
        return [""]

    def oldest(self, unit, before):
        lo, _ = SqliteTarget._bounds(self.c)
        return lo / 1000 if lo is not None and lo < before * 1000 else None

    def compact(self, unit, a, b, iv, meters):
        """Werte zwischen a und b je Raster iv zusammenfassen: Zähler Höchstwert, Zahlen Mittelwert, Text
        letzter Wert."""
        a_ms, b_ms, ivms = int(a * 1000), int(b * 1000), int(iv) * 1000
        before = after = 0
        for sid, verb, feld in self.c.execute("SELECT id, verbindung, feld FROM serien").fetchall():
            is_meter = (verb, feld) in meters
            self.c.execute("BEGIN IMMEDIATE")
            try:
                n = self.c.execute("SELECT COUNT(*) FROM werte WHERE sid=? AND zeit>=? AND zeit<?",
                                   (sid, a_ms, b_ms)).fetchone()[0]
                if n < 2:
                    self.c.execute("ROLLBACK")
                    continue
                nums = self.c.execute(f"SELECT (zeit / {ivms}) * {ivms} AS t, {'MAX' if is_meter else 'AVG'}(num) "
                                      f"FROM werte WHERE sid=? AND zeit>=? AND zeit<? AND num IS NOT NULL GROUP BY t",
                                      (sid, a_ms, b_ms)).fetchall()
                texts: dict[int, str] = {}
                for z, txt in self.c.execute("SELECT zeit, txt FROM werte WHERE sid=? AND zeit>=? AND zeit<? "
                                             "AND num IS NULL ORDER BY zeit", (sid, a_ms, b_ms)):
                    texts[z // ivms * ivms] = txt   # Text/Bool als Text: letzter Wert je Intervall
                rows = [(sid, int(t), float(v), None) for t, v in nums]
                taken = {r[1] for r in rows}   # Zahl und Text im selben Intervall: Zahl gewinnt (Primärschlüssel)
                rows += [(sid, t, None, txt) for t, txt in texts.items() if t not in taken]
                if len(rows) >= n:
                    self.c.execute("ROLLBACK")   # schon verdichtet
                    continue
                self.c.execute("DELETE FROM werte WHERE sid=? AND zeit>=? AND zeit<?", (sid, a_ms, b_ms))
                self.c.executemany("INSERT OR REPLACE INTO werte(sid, zeit, num, txt) VALUES(?,?,?,?)", rows)
                self.c.execute("COMMIT")
            except Exception:
                self.c.execute("ROLLBACK")
                raise
            before += n
            after += len(rows)
        return (before, after) if before else None

    def purge(self, unit, before):
        n = SqliteTarget.delete_before(self.c, int(before * 1000))
        if n:
            SqliteTarget.vacuum(self.c)
        return n

    def preview(self, cutoffs: dict) -> list[dict]:
        lo, _ = SqliteTarget._bounds(self.c)
        total = self.c.execute("SELECT COUNT(*) FROM werte").fetchone()[0]
        items = []
        sids = SqliteTarget._sid_list(self.c)
        for label, ts in cutoffs.items():
            self.t.check_deadline()
            n = sum(self.c.execute("SELECT COUNT(*) FROM werte WHERE sid=? AND zeit<?", (sid, int(ts * 1000)))
                    .fetchone()[0] for sid in sids)
            items.append({"what": label, "before": ts, "values": int(n)})
        return [{"unit": os.path.basename(self.t.path), "oldest": None if lo is None else lo / 1000,
                 "rows": int(total), "items": items}]


def _register():
    """Als erstes Ziel in TARGET_TYPES eintragen (gleiches dict-Objekt, das andere Module importiert haben),
    mit den Aufbewahrungsfeldern und eigenen Werten ab Werk."""
    from .retention import FIELDS
    SqliteTarget.fields = [*SqliteTarget.fields,
                           *(dataclasses.replace(f, default=RETENTION_DEFAULTS.get(f.key, f.default)) for f in FIELDS)]
    rest = {k: v for k, v in _targets.TARGET_TYPES.items() if k != TYPE_ID}
    _targets.TARGET_TYPES.clear()
    _targets.TARGET_TYPES[TYPE_ID] = SqliteTarget
    _targets.TARGET_TYPES.update(rest)


_register()


# ---------------------------------------------------------------- Neuinstallation
SEED_KEY = "internal_db_seeded"
SEED_NAME = "Interne Datenbank"


def seed() -> int | None:
    """Bei einer Neuinstallation (noch keine Verbindung und kein Ziel) die interne Datenbank als Ziel anlegen,
    mit bestätigter Aufbewahrung ab Werk. Läuft nur einmal je Installation; bestehende Installationen bleiben
    unverändert. Abschalten: Umgebungsvariable INTERNAL_DB=0."""
    from . import retention
    if store.get_setting(SEED_KEY):
        return None
    store.set_setting(SEED_KEY, True)
    if str(os.environ.get("INTERNAL_DB", "1")).strip().lower() in ("0", "false", "no", "nein", "aus", "off"):
        return None
    if store.list_targets() or store.list_connections():
        return None
    params = {"file": DEFAULT_FILE, "max_mb": DEFAULT_MAX_MB, **RETENTION_DEFAULTS}
    tid = store.create_target({"name": SEED_NAME, "type": TYPE_ID, "enabled": True, "params": params})
    t = store.get_target(tid)
    store.set_setting(f"retention_ok:{int(tid)}", retention.fingerprint(t))
    log.info("Neuinstallation: Ziel „%s“ angelegt (%s, höchstens %d MB)", SEED_NAME, DEFAULT_FILE, DEFAULT_MAX_MB)
    return tid
