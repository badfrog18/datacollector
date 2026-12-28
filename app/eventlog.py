"""Dauerhaftes Log für Fehler und Warnungen (Verbindungen, Variablen, Datenbanken, Programm).

Ein Fehler, der bei jedem Lesezyklus wiederkommt, ist ein Eintrag mit Beginn, letztem Auftreten, Anzahl und Ende.
Sonst schriebe eine falsch eingestellte Variable im 1-s-Takt 86.400 Zeilen am Tag.

Gespeichert wird in log.db neben der collector.db. Eigene Datei, damit das Log weder die Sicherungen aufbläht noch
die Konfiguration sperrt. Die Lese- und Schreib-Threads ändern nur den Speicher, auf die Platte schreibt ein eigener
Thread. Nach einem harten Abbruch fehlen deshalb höchstens die letzten Sekunden.
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

from . import i18n, store

log = logging.getLogger(__name__)

KINDS = ("verbindung", "datenbank", "programm")
LEVELS = ("error", "warn", "info")
KEEP_DAYS = 90
EXPORT_FORMATS = ("xml", "txt")
MAX_PER_KIND = 20000     # je Art, damit viele Programmmeldungen keine Verbindungsfehler verdrängen
MERGE_S = 600            # kommt dieselbe Meldung so bald wieder, wird der alte Eintrag fortgesetzt (Wackelkontakt)
FLUSH_S = 3              # neue und beendete Einträge
TOUCH_S = 60             # Anzahl und letzter Zeitpunkt laufender Einträge (schont die SSD)
MAX_MSG = 1000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL, last REAL NOT NULL, ended REAL,
    count INTEGER NOT NULL DEFAULT 1,
    level TEXT NOT NULL, kind TEXT NOT NULL,
    source_id INTEGER, source TEXT NOT NULL DEFAULT '', variable TEXT NOT NULL DEFAULT '',
    msg TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS log_last ON log(last);
"""
_RX_HEX = re.compile(r"0x[0-9a-fA-F]+")
_RX_NUM = re.compile(r"\d+")


def _clean(s, n: int) -> str:
    """Text kürzen; einzelne Surrogate kann SQLite nicht speichern."""
    return str(s if s is not None else "")[:n].encode("utf-8", "replace").decode("utf-8")


def _same(kind: str, msg: str) -> str:
    """Vergleichstext: Speicheradressen zählen nie, Zahlen nur bei Programmmeldungen. „5 Datensätze verworfen“ und
    „7 Datensätze verworfen“ derselben Datenbank sind dieselbe Meldung."""
    msg = _RX_HEX.sub("#", msg)
    return msg if kind == "programm" else _RX_NUM.sub("#", msg)


class EventLog:
    """Einträge im Speicher sammeln und gebündelt nach log.db schreiben. Vor start() passiert nichts."""

    def __init__(self):
        self.lock = threading.RLock()      # schützt die Einträge im Speicher, wird nur kurz gehalten
        self.db_lock = threading.RLock()   # schützt die SQLite-Verbindung
        self.db: sqlite3.Connection | None = None
        self._reset()

    def _reset(self):
        self.recent: dict[tuple, dict] = {}   # (Art, Quelle, Variable, Vergleichstext) -> Eintrag
        self.open: dict[tuple, dict] = {}     # (Art, Quelle, Variable) -> Eintrag, der gerade noch besteht
        self.dirty: dict[int, dict] = {}      # id(Eintrag) -> Eintrag, neu oder beendet
        self.touched: dict[int, dict] = {}    # id(Eintrag) -> Eintrag, nur Anzahl/Zeitpunkt geändert
        self._stop = threading.Event()
        self.thread = None
        self._failed = False

    # ---------- Datei ----------
    @staticmethod
    def path() -> str:
        return os.path.join(os.path.dirname(os.path.abspath(store.DB_PATH)), "log.db")

    @staticmethod
    def _open_file(path: str) -> sqlite3.Connection:
        c = sqlite3.connect(path, check_same_thread=False, timeout=5)
        try:
            c.row_factory = sqlite3.Row
            if path != ":memory:" and os.name == "posix":
                os.chmod(path, 0o600)   # vor WAL: -wal und -shm übernehmen die Rechte
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.executescript(_SCHEMA)
            # Nach einem Absturz noch offene Einträge enden mit dem letzten bekannten Auftreten
            c.execute("UPDATE log SET ended=last WHERE ended IS NULL")
            c.commit()
        except Exception:
            c.close()
            raise
        return c

    def _connect(self) -> sqlite3.Connection:
        """log.db öffnen. Ist sie beschädigt, beginnt eine neue; geht auch das nicht, nur im Speicher. Das Log darf
        den Start des Collectors nie verhindern."""
        path = self.path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            return self._open_file(path)
        except (sqlite3.Error, OSError) as e:
            err = e
        if isinstance(err, sqlite3.DatabaseError) and not isinstance(err, sqlite3.OperationalError):
            try:
                for suf in ("-wal", "-shm"):
                    if os.path.exists(path + suf):
                        os.remove(path + suf)
                os.replace(path, path + ".defekt")
                c = self._open_file(path)
                log.warning("Log: %s war beschädigt und wurde neu angelegt (%s)", path, err)
                return c
            except (sqlite3.Error, OSError) as e:
                err = e
        log.warning("Log: %s nicht nutzbar, Einträge gehen beim Neustart verloren: %s", path, err)
        return self._open_file(":memory:")

    def start(self, version: str = ""):
        """Datei öffnen und den Schreib-Thread starten (mehrfacher Aufruf schadet nicht)."""
        with self.db_lock:
            if self.db is not None:
                return
            self._reset()
            self.db = self._connect()
        self.event("programm", None, "datacollector", f"Datencollector {version} gestartet".replace("  ", " "), level="info")
        self.thread = threading.Thread(target=self._run, args=(self._stop,), name="eventlog", daemon=True)
        self.thread.start()

    def stop(self):
        """Offene Einträge beenden, alles schreiben und die Datei schließen."""
        self._stop.set()
        if self.thread:
            self.thread.join(5)
        with self.lock:
            for k in list(self.open):
                self._end(k, None)
        self.flush(everything=True)
        with self.db_lock:
            if self.db is not None:
                self.db.close()
                self.db = None

    def _run(self, stop: threading.Event):
        n = 0
        while not stop.wait(FLUSH_S):
            self.flush(everything=n % (TOUCH_S // FLUSH_S) == 0)
            if n % (3600 // FLUSH_S) == 0:
                self.prune()
            n += 1

    # ---------- Melden (aus beliebigen Threads, nur Speicher) ----------
    def _add(self, kind, sid, vid, source, variable, msg, level, now) -> dict:
        """Eintrag anlegen oder einen gleichen aus den letzten Minuten fortsetzen; self.lock gehalten."""
        msg = _clean(msg, MAX_MSG)
        key = (kind, sid if sid is not None else source, vid, _same(kind, msg))
        e = self.recent.get(key)
        # Noch bestehende immer fortsetzen: Variablen mit langem Abfrageintervall melden sich seltener
        if e is not None and (e["ended"] is None or now - e["last"] <= MERGE_S):
            e.update(last=now, count=e["count"] + 1, msg=msg)
            (self.dirty if e["ended"] is not None else self.touched)[id(e)] = e
            return e
        e = {"id": None, "ts": now, "last": now, "ended": None, "count": 1, "level": level, "kind": kind,
             "source_id": sid, "source": _clean(source, 200), "variable": _clean(variable, 200), "msg": msg}
        self.recent[key] = e
        self.dirty[id(e)] = e
        return e

    def _end(self, key, when):
        """Bestehenden Eintrag beenden; self.lock gehalten. when=None: mit dem letzten Auftreten."""
        e = self.open.pop(key, None)
        if e is not None:
            e["ended"] = when or e["last"]
            self.dirty[id(e)] = e

    def event(self, kind: str, sid, source: str, msg: str, level: str = "warn", variable: str = ""):
        """Einmaliges Ereignis, das nicht andauert (z. B. verworfene Datensätze, Meldung aus dem Programm)."""
        if self.db is None:
            return
        now = time.time()
        with self.lock:
            e = self._add(kind, sid, "event", source, variable, msg, level, now)
            e["ended"] = now
            self.dirty[id(e)] = e

    def problem(self, kind: str, sid: int, source: str, msg: str, level: str = "error", vid=None, variable: str = ""):
        """Andauernder Fehler einer Verbindung, Variable oder Datenbank. Bei jedem Auftreten aufrufen, das Ende
        meldet resolved(). Eine andere Meldung an derselben Stelle beendet die vorige."""
        if self.db is None:
            return
        now = time.time()
        key = (kind, sid, vid)
        with self.lock:
            e = self._add(kind, sid, vid, source, variable, msg, level, now)
            if self.open.get(key) is not e:
                self._end(key, now)
                self.open[key] = e
            if e["ended"] is not None:
                e["ended"] = None
                self.dirty[id(e)] = e

    def resolved(self, kind: str, sid: int, vid=None):
        """Es läuft wieder. Wird bei jedem guten Wert aufgerufen, deshalb erst ohne Sperre nachsehen."""
        key = (kind, sid, vid)
        if key in self.open:
            with self.lock:
                self._end(key, time.time())

    def end_source(self, kind: str, sid: int):
        """Verbindung oder Datenbank gestoppt bzw. neu gestartet: Ihre Einträge gelten nicht mehr als bestehend."""
        with self.lock:
            for k in [k for k in self.open if k[0] == kind and k[1] == sid]:
                self._end(k, None)

    # ---------- Platte ----------
    def flush(self, everything: bool = False):
        """Geänderte Einträge schreiben. everything: auch laufende, bei denen sich nur die Anzahl geändert hat."""
        with self.db_lock:
            if self.db is None:
                return
            now = time.time()
            with self.lock:
                todo = dict(self.dirty)
                self.dirty = {}
                if everything:
                    todo = {**self.touched, **todo}
                    self.touched = {}
                rows = [(e, dict(e)) for e in todo.values()]
                # Beendete Einträge vergessen, die nicht mehr fortgesetzt werden
                for k in [k for k, e in self.recent.items() if e["ended"] is not None and now - e["last"] > MERGE_S]:
                    del self.recent[k]
            if not rows:
                return
            new = []
            try:
                for e, r in rows:
                    if r["id"] is None:
                        cur = self.db.execute(
                            "INSERT INTO log(ts,last,ended,count,level,kind,source_id,source,variable,msg) "
                            "VALUES(:ts,:last,:ended,:count,:level,:kind,:source_id,:source,:variable,:msg)", r)
                        new.append((e, cur.lastrowid))
                    else:
                        self.db.execute("UPDATE log SET last=:last, ended=:ended, count=:count, msg=:msg WHERE id=:id", r)
                self.db.commit()
                self._failed = False
            except (sqlite3.Error, OverflowError) as ex:   # z. B. Datenträger voll: später erneut, Speicher bleibt begrenzt
                try:
                    self.db.rollback()
                except sqlite3.Error:
                    pass
                with self.lock:
                    self.dirty = dict(list({**todo, **self.dirty}.items())[-MAX_PER_KIND:])
                if not self._failed:
                    self._failed = True
                    log.warning("Log: Schreiben nicht möglich: %s", ex)
                return
            with self.lock:   # Nummern erst nach dem Commit vergeben, sonst gingen sie bei einem Fehler ins Leere
                for e, rid in new:
                    e["id"] = rid

    def prune(self):
        """Zu alte und überzählige Einträge löschen."""
        with self.db_lock:
            if self.db is None:
                return
            try:
                self.db.execute("DELETE FROM log WHERE last < ? AND ended IS NOT NULL", (time.time() - KEEP_DAYS * 86400,))
                for k in KINDS:
                    self.db.execute("DELETE FROM log WHERE kind=? AND ended IS NOT NULL AND id <= (SELECT id FROM log "
                                    "WHERE kind=? ORDER BY id DESC LIMIT 1 OFFSET ?)", (k, k, MAX_PER_KIND))
                self.db.commit()
            except sqlite3.Error as e:
                log.debug("Log aufräumen: %s", e)

    def query(self, kind: str = "", source_id: int | None = None, variable: str = "", level: str = "", q: str = "",
              start: float | None = None, end: float | None = None, active: bool = False, limit: int = 100) -> dict:
        """Einträge nach letztem Auftreten, neueste zuerst. total = Treffer ohne limit."""
        self.flush(everything=True)
        where, args = ["1=1"], []
        for col, val in (("kind", kind), ("level", level), ("variable", variable)):
            if val:
                where.append(f"{col}=?")
                args.append(val)
        if source_id is not None:
            where.append("source_id=?")
            args.append(source_id)
        if start is not None:
            where.append("last>=?")
            args.append(start)
        if end is not None:
            where.append("ts<=?")
            args.append(end)
        if active:
            where.append("ended IS NULL")
        if q:
            like = "%" + re.sub(r"([\\%_])", r"\\\1", _clean(q, 200)) + "%"
            where.append("(msg LIKE ? ESCAPE '\\' OR source LIKE ? ESCAPE '\\' OR variable LIKE ? ESCAPE '\\')")
            args += [like] * 3
        w = " AND ".join(where)
        with self.db_lock:
            if self.db is None:
                return {"entries": [], "total": 0}
            total = self.db.execute(f"SELECT COUNT(*) FROM log WHERE {w}", args).fetchone()[0]
            rows = self.db.execute(f"SELECT * FROM log WHERE {w} ORDER BY last DESC, id DESC LIMIT ?", (*args, limit)).fetchall()
        return {"entries": [dict(r) for r in rows], "total": total}



# ---------- Export ----------
# Werte in der XML-Datei wie in /api/v1/log, damit Programme beides gleich auswerten können
API_KIND = {"verbindung": "connection", "datenbank": "database", "programm": "program"}
API_LEVEL = {"error": "error", "warn": "warning", "info": "info"}
_LABEL = {"error": "Fehler", "warn": "Warnung", "info": "Info"}
_RX_CTRL = re.compile(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")   # in XML 1.0 verboten


def _zone(tz: str):
    """Zeitzone des Browsers; der Container läuft oft in UTC. None = Ortszeit des Servers."""
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(tz) if tz else None
    except Exception:  # noqa: BLE001 - unbekannter Name oder keine Zeitzonendaten (Windows)
        return None


def _local(ts: float, zone) -> datetime:
    return datetime.fromtimestamp(ts, timezone.utc).astimezone(zone)


def to_xml(res: dict, version: str, tz: str = "") -> bytes:
    """Ergebnis von query() als XML. Zeiten nach ISO 8601 mit Zeitzone, fehlendes <end> = Fehler besteht noch."""
    zone = _zone(tz)

    def iso(ts):
        return _local(ts, zone).isoformat(timespec="seconds")
    root = ET.Element("log", program="Datencollector", version=version, created=iso(time.time()), count=str(len(res["entries"])))
    for e in res["entries"]:
        x = ET.SubElement(root, "entry", id=str(e["id"]))
        for tag, val in (("start", iso(e["ts"])), ("last", iso(e["last"])), ("end", iso(e["ended"]) if e["ended"] else None),
                         ("count", e["count"]), ("level", API_LEVEL[e["level"]]), ("kind", API_KIND[e["kind"]]),
                         ("source", e["source"]), ("variable", e["variable"] or None), ("message", e["msg"])):
            if val is not None:
                ET.SubElement(x, tag).text = _RX_CTRL.sub("?", str(val))
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"


def to_txt(res: dict, version: str, tz: str = "", lang: str = "de") -> bytes:
    """Ergebnis von query() als Text mit Spalten, eine Zeile je Eintrag. BOM und CRLF für den Windows-Editor."""
    zone = _zone(tz)

    def t(s):
        return i18n.tr(s, lang)

    def when(ts):
        return _local(ts, zone).strftime("%Y-%m-%d %H:%M:%S")
    rows = [[t(h) for h in ("Beginn", "Ende", "Stufe", "Quelle", "Variable", "Anzahl", "Meldung")]]
    for e in res["entries"]:
        prog = e["kind"] == "programm"
        row = [when(e["ts"]), when(e["ended"]) if e["ended"] else t("besteht"), t(_LABEL[e["level"]]),
               t("Programm") if prog else e["source"], e["variable"], str(e["count"]), e["msg"] if prog else t(e["msg"])]
        rows.append([_RX_CTRL.sub("?", " ".join(c.split())) for c in row])
    width = [max(len(r[i]) for r in rows) for i in range(6)]
    lines = [f"Datencollector {version} – {t('Fehler und Warnungen')} – {when(time.time())}", ""]
    for r in rows:
        cells = [r[i].rjust(width[i]) if i == 5 else r[i].ljust(width[i]) for i in range(6)]
        lines.append("  ".join([*cells, r[6]]).rstrip())
    return ("\ufeff" + "\r\n".join(lines) + "\r\n").encode("utf-8", "replace")


LOG = EventLog()
