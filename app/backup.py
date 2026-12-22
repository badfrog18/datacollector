"""Automatische Sicherung der Konfiguration (SQLite-Datei collector.db).

* Täglich zu einer einstellbaren Stunde eine vollständige, konsistente Kopie (SQLite-Backup-API, auch während
  des Betriebs sicher) nach <Datenordner>/backups bzw. BACKUP_DIR. Aufbewahrt werden die letzten N automatischen
  Sicherungen; manuelle, hochgeladene und die Sicherung vor einer Wiederherstellung bleiben, bis man sie löscht.
* Die Kopie enthält alles, was zum Wiederherstellen nötig ist, also auch Passwörter/Tokens der Verbindungen und
  die Passwort-Hashes der Benutzer. Angemeldete Sitzungen werden aus der Kopie entfernt. Dateien und Ordner sind
  nur für den eigenen Benutzer lesbar (0600/0700), Herunterladen und Wiederherstellen nur für Admins.
* Wiederherstellen: erst automatisch eine Sicherung des aktuellen Stands ("vor-wiederherstellung-…"), dann wird
  der Inhalt der Sicherung in die laufende Datenbank kopiert und die Migrationen laufen erneut. Änderungsprotokoll
  und Zählerstände (Laufzeitdaten) bleiben auf dem aktuellen Stand.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
import time

from . import store

log = logging.getLogger(__name__)

DEFAULTS = {"enabled": True, "hour": 3, "keep": 14}
KINDS = ("auto", "manuell", "vor-wiederherstellung", "upload")
NAME_RX = re.compile(r"^(auto|manuell|vor-wiederherstellung|upload)-(\d{8}-\d{6})(-\d+)?\.db$")
MAX_UPLOAD = 64 * 1024 * 1024
REQUIRED_TABLES = {"settings", "connections", "targets", "variables", "users"}
CHECK_S = 60

_lock = threading.Lock()          # nur eine Sicherung/Wiederherstellung gleichzeitig
_thread: threading.Thread | None = None
_stop = threading.Event()
_version = "0"
_last_error = ""
listeners: list = []              # f(name, kind) nach jeder erfolgreichen Sicherung (z. B. zusätzliches Ziel)


class BackupError(ValueError):
    """Problem mit einer Sicherung; der Text wird angezeigt."""

    pass


# ---------- Einstellungen ----------
def cfg() -> dict:
    c = {**DEFAULTS, **(store.get_setting("backup_cfg", {}) or {})}
    c["hour"] = min(23, max(0, int(c["hour"])))
    c["keep"] = min(365, max(1, int(c["keep"])))
    c["enabled"] = bool(c["enabled"])
    return c


def save_cfg(enabled: bool, hour: int, keep: int):
    """Zeitplan speichern und gleich aufräumen, falls weniger Sicherungen behalten werden sollen."""
    store.set_setting("backup_cfg", {"enabled": bool(enabled), "hour": int(hour), "keep": int(keep)})
    prune()


def backup_dir() -> str:
    """Ordner der Sicherungen, wird bei Bedarf angelegt. Nur für den Collector lesbar, weil Zugangsdaten in
    den Sicherungen stehen."""
    d = os.environ.get("BACKUP_DIR") or os.path.join(os.path.dirname(os.path.abspath(store.DB_PATH)), "backups")
    os.makedirs(d, exist_ok=True)
    if os.name == "posix":
        try:
            os.chmod(d, 0o700)
        except OSError:
            pass
    return d


def _path(name: str) -> str:
    """Nur Dateinamen nach festem Muster, nie Pfade (kein ../)."""
    if not isinstance(name, str) or not NAME_RX.fullmatch(name):
        raise BackupError("Ungültiger Name der Sicherung")
    p = os.path.join(backup_dir(), name)
    if not os.path.isfile(p):
        raise FileNotFoundError(name)
    return p


def _new_name(kind: str) -> str:
    """Freier Dateiname aus Art und Zeit, bei mehreren in derselben Sekunde mit Nummer."""
    base = f"{kind}-{time.strftime('%Y%m%d-%H%M%S')}"
    name, i = base + ".db", 1
    while os.path.exists(os.path.join(backup_dir(), name)):
        i += 1
        name = f"{base}-{i}.db"
    return name


def _chmod(p):
    """Datei nur für den eigenen Benutzer lesbar machen (unter Windows regeln das die Ordnerrechte)."""
    if os.name == "posix":
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass


# ---------- Liste ----------
def _meta(p) -> dict:
    """Programmversion aus der Sicherung (steht in settings.backup_meta)."""
    try:
        c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        try:
            r = c.execute("SELECT value FROM settings WHERE key='backup_meta'").fetchone()
        finally:
            c.close()
        return json.loads(r[0]) if r else {}
    except Exception:
        return {}


def list_backups() -> list[dict]:
    """Vorhandene Sicherungen, neueste zuerst. Fremde Dateien im Ordner werden übergangen."""
    out = []
    d = backup_dir()
    for f in os.listdir(d):
        m = NAME_RX.fullmatch(f)
        if not m:
            continue
        p = os.path.join(d, f)
        try:
            st = os.stat(p)
        except OSError:
            continue
        out.append({"name": f, "kind": m.group(1), "size": st.st_size, "created": int(st.st_mtime),
                    "version": _meta(p).get("version", "")})
    out.sort(key=lambda b: (b["created"], b["name"]), reverse=True)
    return out


# ---------- Sichern ----------
def create(kind: str = "manuell") -> dict:
    if kind not in KINDS:
        raise BackupError("Unbekannte Art der Sicherung")
    with _lock:
        return _create_locked(kind)


def _create_locked(kind: str) -> dict:
    """Sicherung schreiben: erst in eine .tmp-Datei, dann umbenennen, damit nie eine halbe Sicherung in der
    Liste steht."""
    global _last_error
    name = _new_name(kind)
    p = os.path.join(backup_dir(), name)
    tmp = p + ".tmp"
    try:
        dst = sqlite3.connect(tmp)
        try:
            with store._lock:
                store.db().commit()
                store.db().backup(dst)
            # collector.db läuft im WAL-Modus; die Sicherung soll eine einzelne, auch schreibgeschützt lesbare Datei sein
            dst.execute("PRAGMA journal_mode=DELETE")
            dst.execute("DELETE FROM sessions")      # Anmeldungen gehören nicht in die Sicherung
            dst.execute("INSERT INTO settings(key,value) VALUES('backup_meta',?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (json.dumps({"version": _version, "created": int(time.time()), "kind": kind}),))
            dst.commit()
            dst.execute("VACUUM")                     # gelöschte Sitzungen auch physisch entfernen
        finally:
            dst.close()
        _chmod(tmp)
        os.replace(tmp, p)
    except Exception as e:
        _last_error = f"{time.strftime('%Y-%m-%d %H:%M')}: {e}"
        log.error("Sicherung fehlgeschlagen: %s", e)
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    _last_error = ""
    log.info("Konfiguration gesichert: %s", name)
    if kind == "auto":
        prune()
    for f in listeners:
        try:
            f(name, kind)
        except Exception as e:
            log.warning("Nach der Sicherung: %s", e)
    return {"name": name}


def prune():
    """Älteste automatische Sicherungen löschen. Von Hand angelegte und hochgeladene bleiben."""
    keep = cfg()["keep"]
    autos = [b for b in list_backups() if b["kind"] == "auto"]
    for b in autos[keep:]:
        try:
            os.remove(os.path.join(backup_dir(), b["name"]))
            log.info("Alte Sicherung gelöscht: %s", b["name"])
        except OSError as e:
            log.warning("Sicherung %s nicht gelöscht: %s", b["name"], e)


def delete(name: str):
    os.remove(_path(name))


def path_for_download(name: str) -> str:
    """Geprüfter Pfad einer Sicherung; _path lässt nur gültige Namen im Sicherungsordner zu."""
    return _path(name)


# ---------- Prüfen und Hochladen ----------
def _vtuple(v):
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", str(v or ""))
    return tuple(int(x) for x in m.groups()) if m else None


def _drop_sidecars(p: str):
    """-wal/-shm, die SQLite beim Lesen einer Datei im WAL-Format anlegt, wieder entfernen."""
    for suf in ("-wal", "-shm", "-journal"):
        try:
            os.remove(p + suf)
        except FileNotFoundError:
            pass
        except OSError as e:
            log.debug("%s%s nicht gelöscht: %s", p, suf, e)


def _to_rollback_journal(p: str):
    """Von Hand kopierte collector.db (WAL-Format, Kopfbytes 18/19 = 2) auf das klassische Format umstellen,
    damit Lesen keine -wal/-shm-Dateien neben der Sicherung anlegt. Eine fehlende -wal-Datei enthielte nur
    Änderungen, die ohnehin nicht mitkopiert wurden."""
    with open(p, "r+b") as f:
        f.seek(18)
        if f.read(2) == b"\x02\x02":
            f.seek(18)
            f.write(b"\x01\x01")


def check_file(p: str) -> dict:
    """Ist das eine Sicherung des Datencollectors, unbeschädigt und nicht von einer neueren Version?"""
    try:
        with open(p, "rb") as f:
            if f.read(16) != b"SQLite format 3\x00":
                raise BackupError("Keine Sicherungsdatei des Datencollectors (keine SQLite-Datenbank)")
        c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        try:
            if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupError("Sicherungsdatei ist beschädigt")
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            # Trigger/Views gibt es im eigenen Schema nicht; aus einer fremden Datei würden sie beim
            # Wiederherstellen in die laufende Datenbank übernommen und dort bei jedem Zugriff mitlaufen.
            extra = c.execute("SELECT count(*) FROM sqlite_master WHERE type IN ('trigger','view')").fetchone()[0]
        finally:
            c.close()
    except sqlite3.DatabaseError as e:
        raise BackupError(f"Sicherungsdatei nicht lesbar: {e}")
    if not REQUIRED_TABLES <= tables:
        raise BackupError("Keine Sicherungsdatei des Datencollectors (Tabellen fehlen)")
    if extra:
        raise BackupError("Keine Sicherungsdatei des Datencollectors (enthält Trigger oder Views)")
    meta = _meta(p)
    bv, cv = _vtuple(meta.get("version")), _vtuple(_version)
    if bv and cv and bv > cv:
        raise BackupError(f"Sicherung stammt von einer neueren Version ({meta['version']}) – bitte zuerst updaten")
    return meta


def save_upload(data: bytes) -> dict:
    """Hochgeladene Sicherung prüfen und ablegen. Wiederhergestellt wird sie erst in einem eigenen Schritt."""
    if len(data) > MAX_UPLOAD:
        raise BackupError("Datei zu groß")
    name = _new_name("upload")
    p = os.path.join(backup_dir(), name)
    tmp = p + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    _chmod(tmp)
    try:
        if data[:16] == b"SQLite format 3\x00":
            _to_rollback_journal(tmp)
        check_file(tmp)
    except Exception:
        os.remove(tmp)
        raise
    finally:
        _drop_sidecars(tmp)
    os.replace(tmp, p)
    return {"name": name}


# ---------- Wiederherstellen ----------
def restore(name: str, before=None, after=None) -> dict:
    """before(): Verbindungen stoppen; after(): Caches leeren, alles neu starten (auch bei Fehler)."""
    p = _path(name)
    _to_rollback_journal(p)   # ältere Uploads einer von Hand kopierten collector.db
    check_file(p)
    with _lock:
        safety = _create_locked("vor-wiederherstellung")["name"]
        if before:
            before()
        try:
            src = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
            conv = None
            try:
                with store._lock:
                    live = store.db()
                    live.commit()
                    # andere Seitengröße: backup() in die laufende WAL-Datenbank ginge nicht ("readonly database");
                    # dann über VACUUM INTO mit der Seitengröße der laufenden Datenbank umkopieren
                    ps = live.execute("PRAGMA page_size").fetchone()[0]
                    if src.execute("PRAGMA page_size").fetchone()[0] != ps:
                        conv = p + ".conv"
                        _drop_sidecars(conv)
                        if os.path.exists(conv):
                            os.remove(conv)
                        src.execute(f"PRAGMA page_size={int(ps)}")
                        src.execute("VACUUM INTO ?", (conv,))
                        src.close()
                        src = sqlite3.connect(conv)
                        src.execute("PRAGMA journal_mode=DELETE")
                    # Laufzeitdaten statt Konfiguration: Änderungsprotokoll, Zählerstände und Formel-Summen bleiben aktuell
                    audit = live.execute("SELECT ts,username,action,detail FROM audit ORDER BY id").fetchall()
                    meters = live.execute("SELECT key,value FROM settings WHERE key LIKE 'meter_state:%' "
                                          "OR key LIKE 'formula_state:%'").fetchall()
                    # widerrufene API-Tokens dürfen durch eine ältere Sicherung nicht wieder gültig werden
                    tok_live = {r[0] for r in live.execute("SELECT token_hash FROM api_tokens")}
                    src.backup(live)                  # ersetzt den gesamten Inhalt der laufenden Datenbank
                    live = store.reopen()             # Schema/Migrationen für Sicherungen älterer Versionen
                    live.execute("DELETE FROM sessions")
                    live.execute("DELETE FROM settings WHERE key='backup_meta'")
                    live.execute("DELETE FROM audit")
                    live.executemany("INSERT INTO audit(ts,username,action,detail) VALUES(?,?,?,?)", [tuple(r) for r in audit])
                    live.execute("DELETE FROM settings WHERE key LIKE 'meter_state:%' OR key LIKE 'formula_state:%'")
                    live.executemany("INSERT INTO settings(key,value) VALUES(?,?)", [tuple(r) for r in meters])
                    for (h,) in live.execute("SELECT token_hash FROM api_tokens").fetchall():
                        if h not in tok_live:
                            live.execute("DELETE FROM api_tokens WHERE token_hash=?", (h,))
                    live.commit()
            finally:
                src.close()
                _drop_sidecars(p)
                if conv:
                    for x in (conv,):
                        try:
                            os.remove(x)
                        except OSError:
                            pass
                    _drop_sidecars(conv)
        finally:
            if after:
                after()
    store.secure_files()
    log.warning("Konfiguration aus Sicherung %s wiederhergestellt (vorheriger Stand: %s)", name, safety)
    return {"restored": name, "safety": safety}


# ---------- Zeitplan ----------
def _due(now: float | None = None) -> bool:
    c = cfg()
    if not c["enabled"]:
        return False
    lt = time.localtime(now)
    if lt.tm_hour < c["hour"]:
        return False
    today = time.strftime("%Y%m%d", lt)
    return not any(b["kind"] == "auto" and b["name"].startswith(f"auto-{today}") for b in list_backups())


def _loop():
    """Prüft jede Minute, ob die tägliche Sicherung fällig ist."""
    while not _stop.wait(CHECK_S):
        try:
            if _due():
                create("auto")
        except Exception as e:   # z. B. Platte voll – nächster Versuch in einer Minute wäre zu oft
            log.debug("Automatische Sicherung: %s", e)
            _stop.wait(3600)


def last_error() -> str:
    return _last_error


def state() -> dict:
    """Einstellungen und letzter Stand für die Oberfläche."""
    autos = [b for b in list_backups() if b["kind"] == "auto"]
    return {**cfg(), "dir": backup_dir(), "error": _last_error, "last_auto": autos[0]["created"] if autos else None}


def start(version: str):
    global _thread, _version
    _version = version
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="backup", daemon=True)
    _thread.start()


def stop():
    _stop.set()
