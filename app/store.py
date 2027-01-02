"""Konfiguration in SQLite (/data/collector.db)."""
from __future__ import annotations

import json
import logging
import math
import os
import re
import sqlite3
import threading
import time

from . import units

DB_PATH = os.environ.get("COLLECTOR_DB", "/data/collector.db")
_lock = threading.RLock()
log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    type TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 0,
    interval_s REAL NOT NULL DEFAULT 5,
    measurement TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '{}',
    params TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS targets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    type TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    params TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS variables (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    connection_id INTEGER NOT NULL REFERENCES connections(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    measurement TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '{}',
    scale REAL NOT NULL DEFAULT 1,
    offset REAL NOT NULL DEFAULT 0,
    params TEXT NOT NULL DEFAULT '{}',
    meter TEXT NOT NULL DEFAULT '{}',
    unit TEXT NOT NULL DEFAULT '',
    interval_s REAL NOT NULL DEFAULT 0,
    UNIQUE(connection_id, name)
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display TEXT NOT NULL DEFAULT '',
    pw_hash TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'betrachter',
    source TEXT NOT NULL DEFAULT 'lokal',
    enabled INTEGER NOT NULL DEFAULT 1,
    views TEXT NOT NULL DEFAULT '[]',
    last_login REAL,
    lang TEXT NOT NULL DEFAULT '',
    ad_checked REAL,
    ad_block TEXT NOT NULL DEFAULT '',
    ad_login TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS views (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    target INTEGER,
    items TEXT NOT NULL DEFAULT '[]',
    range_s INTEGER NOT NULL DEFAULT 86400,
    split INTEGER NOT NULL DEFAULT 1,
    shared INTEGER NOT NULL DEFAULT 1,
    period TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires REAL NOT NULL,
    created REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS api_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    hint TEXT NOT NULL DEFAULT '',
    scope TEXT NOT NULL DEFAULT 'read',
    created REAL NOT NULL,
    expires REAL,
    last_used REAL,
    last_ip TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    username TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT ''
);
"""


def _conn():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    if os.name == "posix":
        os.umask(0o077)   # neue Dateien (DB, Puffer, Zertifikate) nur für den eigenen Benutzer
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    # WAL + synchronous=NORMAL: ein Commit (Zählerstände, Formelzustände, Sitzungen) wartet nicht mehr auf
    # fsync der Hauptdatei, Lesende blockieren Schreibende nicht. Bei Stromausfall gehen höchstens die letzten
    # Commits verloren, die Datei bleibt konsistent. Geht WAL nicht (z. B. Netzlaufwerk), bleibt es beim Journal.
    try:
        mode = c.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        if str(mode).lower() == "wal":
            c.execute("PRAGMA synchronous=NORMAL")
        else:
            logging.getLogger(__name__).warning("collector.db: WAL nicht möglich (Modus %s)", mode)
    except sqlite3.Error as e:
        logging.getLogger(__name__).warning("collector.db: WAL nicht möglich: %s", e)
    return c


_db = None
# Variablenliste je (Verbindung, nur_aktiv): jeder Lesezyklus fragt sie ab (bei 1000 Variablen ~14 ms Parsen).
# Geleert bei jeder Änderung an Variablen/Verbindungen hier im Modul und beim (Neu-)Öffnen der Datenbank
# (Wiederherstellen einer Sicherung, Tests). Andere Module schreiben diese Tabellen nicht direkt.
_var_cache: dict = {}
# Zählt bei jeder Änderung an Verbindungen, Variablen oder Zielen hoch. Wer daraus Abgeleitetes zwischenspeichert
# (Dashboard, Oberfläche), erkennt daran, dass es veraltet ist. Vor dem Lesen der Daten abfragen, nicht danach.
_config_gen = 0


def durable():
    """Nach sicherheitsrelevanten Änderungen (Token widerrufen, Benutzer sperren/löschen, Passwort, Sitzungen
    beenden) sofort auf die Platte: mit WAL + synchronous=NORMAL könnte ein Stromausfall die letzten Commits
    sonst verwerfen. Aufrufer hält store._lock oder nicht – beides geht (RLock)."""
    with _lock:
        try:
            db().execute("PRAGMA wal_checkpoint(FULL)").fetchall()
        except sqlite3.Error as e:   # z. B. kein WAL möglich: dann ist der Commit ohnehin synchron
            logging.getLogger(__name__).debug("wal_checkpoint: %s", e)


def config_gen() -> int:
    """Stand der Konfiguration, siehe _config_gen."""
    with _lock:
        db()   # ein (Neu-)Öffnen der Datenbank zählt als Änderung
        return _config_gen


def _config_changed():
    """Nach jeder Änderung an Verbindungen, Variablen oder Zielen aufrufen, mit gehaltener Sperre."""
    global _config_gen
    _config_gen += 1


def _vars_changed():
    """Zwischenspeicher der Variablen verwerfen, nach jeder Änderung an ihnen."""
    _var_cache.clear()
    _config_changed()


def db():
    """Gemeinsame Verbindung, beim ersten Zugriff geöffnet. Dabei werden fehlende Spalten älterer Versionen
    ergänzt, so läuft ein Update ohne eigenen Schritt."""
    global _db
    with _lock:
        if _db is None:
            _vars_changed()
            _db = _conn()
            _db.executescript(SCHEMA)
            cols = [r["name"] for r in _db.execute("PRAGMA table_info(connections)")]
            if "targets" not in cols:
                _db.execute("ALTER TABLE connections ADD COLUMN targets TEXT NOT NULL DEFAULT '[]'")
            if "write" not in cols:  # Schreibmodus (immer / bei Änderung), seit v0.12
                _db.execute("ALTER TABLE connections ADD COLUMN write TEXT NOT NULL DEFAULT '{}'")
            if "folder" not in cols:  # Ordner im Gerätebaum als JSON-Liste, seit v0.35
                _db.execute("ALTER TABLE connections ADD COLUMN folder TEXT NOT NULL DEFAULT '[]'")
            if "write" not in [r["name"] for r in _db.execute("PRAGMA table_info(variables)")]:
                _db.execute("ALTER TABLE variables ADD COLUMN write TEXT NOT NULL DEFAULT '{}'")
            vcols = [r["name"] for r in _db.execute("PRAGMA table_info(variables)")]
            if "meter" not in vcols:  # Zähler-Einstellungen, seit v0.22
                _db.execute("ALTER TABLE variables ADD COLUMN meter TEXT NOT NULL DEFAULT '{}'")
            if "unit" not in vcols:  # Einheit je Variable, seit v0.24 (bisher nur beim Zähler)
                _db.execute("ALTER TABLE variables ADD COLUMN unit TEXT NOT NULL DEFAULT ''")
                _migrate_meter_units(_db)
            if "interval_s" not in vcols:  # Abfrageintervall je Variable, seit v0.28 (0 = wie Verbindung)
                _db.execute("ALTER TABLE variables ADD COLUMN interval_s REAL NOT NULL DEFAULT 0")
            if "kind" not in vcols:  # '' = vom Gerät gelesen, 'status' = Verbindungsstatus (1/0), seit v0.34
                _db.execute("ALTER TABLE variables ADD COLUMN kind TEXT NOT NULL DEFAULT ''")
            if "period" not in [r["name"] for r in _db.execute("PRAGMA table_info(views)")]:  # Verbrauchsansicht, seit v0.22
                _db.execute("ALTER TABLE views ADD COLUMN period TEXT NOT NULL DEFAULT ''")
            if "lang" not in [r["name"] for r in _db.execute("PRAGMA table_info(users)")]:  # Sprache, seit v0.21
                _db.execute("ALTER TABLE users ADD COLUMN lang TEXT NOT NULL DEFAULT ''")
            ucols = [r["name"] for r in _db.execute("PRAGMA table_info(users)")]
            if "ad_checked" not in ucols:  # Neuprüfung von Domänenbenutzern, seit v0.25
                _db.execute("ALTER TABLE users ADD COLUMN ad_checked REAL")
                _db.execute("UPDATE users SET ad_checked=? WHERE source='ad'", (time.time(),))
            if "ad_block" not in ucols:
                _db.execute("ALTER TABLE users ADD COLUMN ad_block TEXT NOT NULL DEFAULT ''")
            if "ad_login" not in ucols:  # Anmeldename für die Neuprüfung über den Benutzerfilter, seit v0.25.1
                _db.execute("ALTER TABLE users ADD COLUMN ad_login TEXT NOT NULL DEFAULT ''")
            if "created" not in [r["name"] for r in _db.execute("PRAGMA table_info(sessions)")]:
                # Beginn der Sitzung (absolute Höchstdauer); alte Sitzungen: ungefähr aus dem Ablauf (gleitend 12 h)
                _db.execute("ALTER TABLE sessions ADD COLUMN created REAL NOT NULL DEFAULT 0")
                _db.execute("UPDATE sessions SET created=expires-?",
                            (float(os.environ.get("SESSION_HOURS", "12")) * 3600,))
            _db.commit()
            _migrate_influx(_db)
            _migrate_s7_addresses(_db)
        return _db


def reopen():
    """Verbindung neu öffnen, damit Schema und Migrationen erneut laufen (nach Wiederherstellen einer Sicherung)."""
    global _db
    with _lock:
        if _db is not None:
            _db.close()
            _db = None
        return db()


def _migrate_meter_units(c):
    """Bisherige Zähler-Einheit (meter.unit) als Einheit der Variable übernehmen."""
    for r in c.execute("SELECT id, meter FROM variables WHERE meter != '{}'").fetchall():
        try:
            u = units.safe((json.loads(r["meter"] or "{}") or {}).get("unit") or "")
        except ValueError:
            continue
        if u:
            c.execute("UPDATE variables SET unit=? WHERE id=?", (u, r["id"]))


def _migrate_s7_addresses(c):
    """S7CommPlus bis v0.27: Bausteinnamen mit Umlauten kamen falsch dekodiert aus „Durchsuchen“
    („FuÃ\x9fboden“). Gespeicherte Adressen auf die richtige Schreibweise bringen (seit v0.28)."""
    from .plugins._s7common import fix_symbolic
    if c.execute("SELECT 1 FROM settings WHERE key='migrated_s7_umlaut'").fetchone():
        return
    rows = c.execute("SELECT v.id, v.params FROM variables v JOIN connections k ON k.id = v.connection_id "
                     "WHERE k.type = 's7plus'").fetchall()
    n = 0
    for r in rows:
        try:
            p = json.loads(r["params"] or "{}")
        except ValueError:
            continue
        if not isinstance(p, dict):
            continue
        a = p.get("address")
        if isinstance(a, str) and not a.isascii():
            fixed = fix_symbolic(a)
            if fixed != a.strip():
                p["address"] = fixed
                c.execute("UPDATE variables SET params=? WHERE id=?", (json.dumps(p), r["id"]))
                n += 1
    c.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('migrated_s7_umlaut', ?)", (json.dumps(n),))
    c.commit()
    if n:
        log.info("S7CommPlus: %d Adressen mit Umlauten korrigiert", n)


def _migrate_influx(c):
    """Alte InfluxDB-Einstellung (v0.1/v0.2) in ein Schreibziel umwandeln."""
    r = c.execute("SELECT value FROM settings WHERE key='influx'").fetchone()
    if not r:
        return
    cfg = json.loads(r["value"])
    if cfg.get("url") and not c.execute("SELECT 1 FROM targets WHERE type='influxdb'").fetchone():
        params = {k: cfg.get(k, "") for k in ("url", "org", "bucket", "token")}
        c.execute("INSERT INTO targets(name,type,enabled,params) VALUES(?,?,1,?)",
                  ("InfluxDB", "influxdb", json.dumps(params)))
    c.execute("DELETE FROM settings WHERE key='influx'")
    c.commit()


def _row(r, json_cols=("params", "tags", "targets", "write", "meter", "folder")):
    """Datenbankzeile als dict, JSON-Spalten ausgepackt."""
    d = dict(r)
    for k in json_cols:
        if k in d:
            d[k] = json.loads(d[k] or "{}")
    if "enabled" in d:
        d["enabled"] = bool(d["enabled"])
    return d


# ---------- settings ----------
def get_setting(key, default=None):
    with _lock:
        r = db().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(r["value"]) if r else default


def set_setting(key, value):
    """Einstellung speichern (als JSON), vorhandene wird ersetzt."""
    with _lock:
        db().execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, json.dumps(value)))
        db().commit()


# ---------- connections ----------
CONN_COLS = ("name", "type", "enabled", "interval_s", "measurement", "tags", "params", "targets", "write", "folder")
TARGET_COLS = ("name", "type", "enabled", "params")
VAR_COLS = ("name", "enabled", "measurement", "tags", "scale", "offset", "params", "write", "meter", "unit", "interval_s",
            "kind")


def _prep(data, cols):
    """Eingaben auf bekannte Spalten reduzieren und in Datenbankwerte wandeln. Die Spaltennamen im SQL kommen
    damit nie vom Benutzer."""
    out = {}
    for k in cols:
        if k in data:
            v = data[k]
            if k == "targets":
                v = json.dumps([int(x) for x in (v or [])])
            elif k == "folder":
                v = json.dumps(folder_path(v), ensure_ascii=False)
            elif k in ("params", "tags", "write", "meter"):
                v = json.dumps(v or {})
            elif k == "enabled":
                v = 1 if v else 0
            elif k == "interval_s" and cols is VAR_COLS:
                v = var_interval(v)
            elif k == "kind":   # kommt beim Import aus einer fremden Datei
                v = STATUS if v == STATUS else ""
            out[k] = v
    return out


#: Art der Variable, die den Verbindungsstatus aufzeichnet. Sie wird nicht vom Gerät gelesen (collector.Worker).
STATUS = "status"
STATUS_NAME = "Verbindungsstatus"

MAX_INTERVAL_S = 7 * 86400


def finite_num(x, label: str, lo: float = -1e15, hi: float = 1e15) -> float:
    """Zahl (auch als Text "1.5") im Bereich lo..hi, nicht NaN/unendlich, kein bool – sonst ValueError."""
    if isinstance(x, bool):
        raise ValueError(f"{label}: Zahl erwartet")
    try:
        f = float(x)
    except (TypeError, ValueError):
        raise ValueError(f"{label}: Zahl erwartet") from None
    if not math.isfinite(f) or not lo <= f <= hi:
        raise ValueError(f"{label}: Zahl von {lo:g} bis {hi:g} erwartet")
    return f


MAX_FOLDER_DEPTH = 4
MAX_FOLDER_NAME = 60


def folder_path(x) -> list[str]:
    """Ordner einer Verbindung prüfen: Liste mit höchstens vier Namen von oben nach unten, leer = ohne Ordner. Eine Liste
    statt eines Textes mit Trennzeichen, damit Namen wie „Heizung/Lüftung“ möglich sind. Ungültig -> ValueError."""
    if x is None:
        return []
    if not isinstance(x, (list, tuple)) or not all(isinstance(n, str) for n in x):
        raise ValueError("Ordner: Liste mit Namen erwartet")
    path = [n.strip() for n in x]
    while path and not path[-1]:
        path.pop()
    if len(path) > MAX_FOLDER_DEPTH:
        raise ValueError(f"Ordner: höchstens {MAX_FOLDER_DEPTH} Ebenen möglich")
    if not all(path):
        raise ValueError("Ordner: Ebenen ohne Lücke von oben nach unten ausfüllen")
    for n in path:
        if len(n) > MAX_FOLDER_NAME:
            raise ValueError(f"Ordner: Name zu lang (höchstens {MAX_FOLDER_NAME} Zeichen)")
        if not n.isprintable():
            raise ValueError("Ordner: Name enthält Steuerzeichen")
    return path


def var_interval(x) -> float:
    """Abfrageintervall einer Variable: 0 = wie Verbindung, sonst 0,1 s bis 7 Tage. Ungültig -> 0."""
    try:
        x = float(x or 0)
    except (TypeError, ValueError):
        return 0.0
    if not x > 0 or x != x:   # 0, negativ, NaN
        return 0.0
    return min(max(x, 0.1), MAX_INTERVAL_S)


def list_connections():
    with _lock:
        rows = db().execute("SELECT * FROM connections ORDER BY name").fetchall()
    return [_row(r) for r in rows]


def get_connection(cid):
    with _lock:
        r = db().execute("SELECT * FROM connections WHERE id=?", (cid,)).fetchone()
    return _row(r) if r else None


def create_connection(data):
    """Verbindung anlegen, liefert die ID."""
    d = _prep(data, CONN_COLS)
    with _lock:
        cur = db().execute(f"INSERT INTO connections({','.join(d)}) VALUES({','.join('?' * len(d))})", tuple(d.values()))
        db().commit()
        _config_changed()
        return cur.lastrowid


def update_connection(cid, data):
    d = _prep(data, CONN_COLS)
    if not d:
        return
    with _lock:
        db().execute(f"UPDATE connections SET {','.join(k + '=?' for k in d)} WHERE id=?", (*d.values(), cid))
        db().commit()
        _config_changed()


def move_folder(old: list[str], new: list[str]) -> int:
    """Ordner samt Unterordnern umbenennen oder verschieben, liefert die Anzahl der Verbindungen. Ein kürzerer Pfad löst
    den Ordner auf, gibt es den neuen schon, werden beide zusammengelegt. Ordner gibt es nur als Angabe an den
    Verbindungen, deshalb hier alle auf einmal: Scheitert eine (zu tief), bleibt alles, wie es war."""
    old, new = folder_path(old), folder_path(new)
    if not old:
        raise ValueError("Ordner fehlt")
    with _lock:
        rows = [(json.dumps(folder_path(new + c["folder"][len(old):]), ensure_ascii=False), c["id"])
                for c in list_connections() if c["folder"][:len(old)] == old]
        if rows:
            db().executemany("UPDATE connections SET folder=? WHERE id=?", rows)
            db().commit()
            _config_changed()
    return len(rows)


def _drop_var_states(vids):
    """Gesicherten Zustand gelöschter Variablen (Zähler, Formel-Zeitfunktionen) mit entfernen."""
    keys = [f"{p}:{int(v)}" for v in vids for p in ("meter_state", "formula_state")]
    if keys:
        db().execute(f"DELETE FROM settings WHERE key IN ({','.join('?' * len(keys))})", keys)


def delete_connection(cid):
    """Verbindung löschen; ihre Variablen gehen über den Fremdschlüssel mit, deren Zustände hier."""
    with _lock:
        vids = [r[0] for r in db().execute("SELECT id FROM variables WHERE connection_id=?", (cid,))]
        db().execute("DELETE FROM connections WHERE id=?", (cid,))
        _drop_var_states(vids)
        db().commit()
        _vars_changed()


# ---------- targets ----------
def list_targets():
    with _lock:
        rows = db().execute("SELECT * FROM targets ORDER BY name").fetchall()
    return [_row(r) for r in rows]


def get_target(tid):
    with _lock:
        r = db().execute("SELECT * FROM targets WHERE id=?", (tid,)).fetchone()
    return _row(r) if r else None


def create_target(data):
    """Schreibziel anlegen, liefert die ID."""
    d = _prep(data, TARGET_COLS)
    with _lock:
        cur = db().execute(f"INSERT INTO targets({','.join(d)}) VALUES({','.join('?' * len(d))})", tuple(d.values()))
        db().commit()
        _config_changed()
        return cur.lastrowid


def update_target(tid, data):
    d = _prep(data, TARGET_COLS)
    with _lock:
        db().execute(f"UPDATE targets SET {','.join(k + '=?' for k in d)} WHERE id=?", (*d.values(), tid))
        db().commit()
        _config_changed()


def delete_target(tid):
    with _lock:
        db().execute("DELETE FROM targets WHERE id=?", (tid,))
        db().commit()
        _config_changed()


# ---------- variables ----------
def list_variables(cid, only_enabled=False):
    return _list_variables(cid, " AND enabled=1" if only_enabled else "")


def status_variables(cid) -> list[dict]:
    """Aktive Variablen für den Verbindungsstatus. Eigene Abfrage, weil der Wächter sie bei jeder ausgefallenen Verbindung
    jede Sekunde braucht: Alle Variablen zu kopieren, würde ihn bei großen Anlagen aufhalten."""
    return _list_variables(cid, f" AND enabled=1 AND kind='{STATUS}'")


def _list_variables(cid, where: str) -> list[dict]:
    """Variablen einer Verbindung, zwischengespeichert bis zur nächsten Änderung. „where“ nur als fester Text."""
    q = f"SELECT * FROM variables WHERE connection_id=?{where} ORDER BY name"
    with _lock:
        conn = db()
        key = (cid, where)
        hit = _var_cache.get(key)
        if hit is None or hit[0] is not conn:
            hit = (conn, [_row(r) for r in conn.execute(q, (cid,)).fetchall()])
            if len(_var_cache) > 2000:
                _var_cache.clear()
            _var_cache[key] = hit
        rows = hit[1]
    # Kopien (auch der JSON-Spalten), damit Aufrufer den Zwischenspeicher nicht verändern
    return [{**v, **{k: (dict(v[k]) if isinstance(v[k], dict) else list(v[k]) if isinstance(v[k], list) else v[k])
                     for k in ("params", "tags", "targets", "write", "meter") if k in v}} for v in rows]


def get_variable(vid):
    with _lock:
        r = db().execute("SELECT * FROM variables WHERE id=?", (vid,)).fetchone()
    return _row(r) if r else None


def create_variable(cid, data):
    """Variable anlegen, liefert die ID."""
    d = _prep(data, VAR_COLS)
    d["connection_id"] = cid
    with _lock:
        cur = db().execute(f"INSERT INTO variables({','.join(d)}) VALUES({','.join('?' * len(d))})", tuple(d.values()))
        db().commit()
        _vars_changed()
        return cur.lastrowid


def update_variable(vid, data):
    d = _prep(data, VAR_COLS)
    if not d:
        return
    with _lock:
        db().execute(f"UPDATE variables SET {','.join(k + '=?' for k in d)} WHERE id=?", (*d.values(), vid))
        db().commit()
        _vars_changed()


def delete_variable(vid):
    """Variable samt gespeichertem Zustand (Zähler, Formel) löschen. Werte in der Datenbank bleiben."""
    with _lock:
        db().execute("DELETE FROM variables WHERE id=?", (vid,))
        _drop_var_states([vid])
        db().commit()
        _vars_changed()


def is_status(v: dict) -> bool:
    """Zeichnet diese Variable den Verbindungsstatus auf?"""
    return v.get("kind") == STATUS


def device_variables(variables: list[dict]) -> list[dict]:
    """Nur die Variablen, die vom Gerät kommen, ohne den Verbindungsstatus."""
    return [v for v in variables if not is_status(v)]


def records_status(cid) -> bool:
    """Wird der Verbindungsstatus aufgezeichnet?"""
    return bool(status_variables(cid))


def set_record_status(cid, on: bool):
    """Verbindungsstatus ein- oder ausschalten. Die Statusvariable selbst ist die Einstellung. Beim Ausschalten wird sie
    nur deaktiviert, damit Alarme und Kacheln darauf erhalten bleiben."""
    with _lock:
        variables = list_variables(cid)
        own = [v for v in variables if is_status(v)]
        if on and not own:
            names, name, n = {v["name"] for v in variables}, STATUS_NAME, 2
            while name in names:
                name, n = f"{STATUS_NAME}_{n}", n + 1
            create_variable(cid, {"name": name, "enabled": True, "kind": STATUS})
        elif on and not any(v["enabled"] for v in own):
            update_variable(own[0]["id"], {"enabled": True})
        elif not on:
            for v in own:
                if v["enabled"]:
                    update_variable(v["id"], {"enabled": False})


# ---------- Export / Import ----------
def export_all():
    conns = list_connections()
    for c in conns:
        c["variables"] = list_variables(c["id"])
    tg = []
    for t in list_targets():
        t = dict(t)
        t["params"] = {k: v for k, v in t["params"].items() if k not in ("token", "password")}
        tg.append(t)
    nt = dict(get_setting("notify", {}) or {})
    nt["channels"] = [{**c, "params": {k: v for k, v in c.get("params", {}).items()
                                       if k not in ("password", "app_token", "bot_token", "token", "webhook", "url")}}
                      for c in nt.get("channels", [])]
    # Grenzwert-Alarme mit Namen statt IDs, damit sie nach dem Import wieder passen
    vnames = {v["id"]: (c["name"], v["name"]) for c in conns for v in c["variables"]}
    al = [{**r, "ref": list(vnames[r["vid"]])} for r in (get_setting("alarms", {}) or {}).get("rules", [])
          if r.get("vid") in vnames]
    an = [{**r, "ref": list(vnames[r["vid"]]), "ref2": list(vnames[r["ref_vid"]]) if r.get("ref_vid") in vnames else None}
          for r in (get_setting("anomaly", {}) or {}).get("rules", []) if r.get("vid") in vnames]
    rp = [{**r, "refs": [list(vnames[v]) for v in r.get("items", []) if v in vnames]}
          for r in (get_setting("reports", {}) or {}).get("items", [])]
    db_ = (get_setting("dashboards", {}) or {}).get("items", [])   # Kacheln verweisen schon über Namen
    from . import dash_images
    imgs = dash_images.export({t["img"] for d in db_ for t in d.get("tiles", []) if t.get("img")})
    return {"version": 2, "targets": tg, "connections": conns, "notify": nt, "alarms": al, "anomalies": an, "reports": rp, "dashboards": db_,
            **({"dashboard_images": imgs} if imgs else {})}


def _clean_channels(cfg):
    """Benachrichtigung aus einem Export: Kanal-IDs landen in Adressen der Oberfläche, ungültige bekommen eine neue."""
    import uuid
    if not isinstance(cfg, dict):
        return {}
    chans = [c for c in cfg.get("channels") or [] if isinstance(c, dict)]
    return {**cfg, "channels": [c if re.fullmatch(r"[0-9A-Za-z_-]{1,32}", str(c.get("id") or "")) else
                                {**c, "id": uuid.uuid4().hex[:8]} for c in chans]}


def import_all(data, replace=False):
    """Konfiguration aus einem Export übernehmen. IDs werden neu vergeben und Verweise umgeschrieben; mit
    replace fallen vorhandene Verbindungen vorher weg."""
    with _lock:
        if replace:
            db().execute("DELETE FROM connections")
            db().commit()
            _vars_changed()
        if data.get("notify") and not get_setting("notify"):
            set_setting("notify", _clean_channels(data["notify"]))
        id_map, var_map = {}, {}
        for t in data.get("targets", []):
            old = t.pop("id", None)
            ex = db().execute("SELECT id FROM targets WHERE name=?", (t["name"],)).fetchone()
            if not ex and t.get("type") == "sqlite":   # gleiche Datei = gleiche Datenbank, nicht doppelt anlegen
                from .internal_db import file_owner
                ex = file_owner(t.get("params"))
            id_map[old] = ex["id"] if ex else create_target(t)
        for c in data.get("connections", []):
            c["targets"] = [id_map.get(x, x) for x in c.get("targets", [])]
            variables = c.pop("variables", [])
            c.pop("id", None)
            orig = c["name"]
            existing = db().execute("SELECT id FROM connections WHERE name=?", (c["name"],)).fetchone()
            if existing:
                c["name"] = c["name"] + " (Import)"
            cid = create_connection(c)
            for v in variables:
                v.pop("id", None)
                v.pop("connection_id", None)
                if not v.get("unit") and isinstance(v.get("meter"), dict):
                    v["unit"] = v["meter"].get("unit") or ""   # Export vor v0.24: Einheit nur beim Zähler
                v["unit"] = units.safe(v.get("unit"))
                var_map[(orig, v.get("name"))] = create_variable(cid, v)
        rules = data.get("alarms")
        if isinstance(rules, list) and rules and not (get_setting("alarms", {}) or {}).get("rules"):
            from .alarms import MAX_RULES, clean_rule
            out = []
            for r in rules[:MAX_RULES]:
                ref = r.get("ref") if isinstance(r, dict) else None
                vid = var_map.get(tuple(ref)) if isinstance(ref, list) and len(ref) == 2 else None
                if vid is None:
                    continue
                try:
                    out.append(clean_rule({**r, "vid": vid}))
                except ValueError:
                    pass
            if out:
                set_setting("alarms", {"rules": out})
        rules = data.get("anomalies")
        if isinstance(rules, list) and rules and not (get_setting("anomaly", {}) or {}).get("rules"):
            from .anomaly import MAX_RULES as MAX_AN, clean_rule as clean_an
            out = []
            for r in rules[:MAX_AN]:
                if not isinstance(r, dict):
                    continue
                ref, ref2 = r.get("ref"), r.get("ref2")
                vid = var_map.get(tuple(ref)) if isinstance(ref, list) and len(ref) == 2 else None
                rvid = var_map.get(tuple(ref2)) if isinstance(ref2, list) and len(ref2) == 2 else None
                if vid is None or (r.get("ref_vid") and rvid is None):
                    continue
                try:
                    out.append(clean_an({**r, "vid": vid, "ref_vid": rvid}))
                except ValueError:
                    pass
            if out:
                set_setting("anomaly", {"rules": out})
        reps = data.get("reports")
        if isinstance(reps, list) and reps and not (get_setting("reports", {}) or {}).get("items"):
            out = []
            for r in reps[:50]:
                if not isinstance(r, dict):
                    continue
                items = [var_map.get(tuple(x)) for x in r.get("refs") or [] if isinstance(x, list) and len(x) == 2]
                items = [v for v in items if v is not None]
                if items and r.get("target") in id_map:
                    from .i18n import languages
                    from .report import clean as clean_report
                    chans = {str(c.get("id")) for c in (get_setting("notify", {}) or {}).get("channels", [])}
                    try:
                        out.append(clean_report({**r, "items": items, "target": id_map[r["target"]]}, set(items),
                                                {id_map[r["target"]]}, chans, set(languages())))
                    except ValueError:
                        pass
            if out:
                set_setting("reports", {"items": out})
        dashs = data.get("dashboards")
        if isinstance(dashs, list) and dashs and not (get_setting("dashboards", {}) or {}).get("items"):
            from .dashboard import MAX_DASHBOARDS, clean as clean_dash
            from .dash_images import import_ as import_images
            import_images(data.get("dashboard_images"))   # vor den Kacheln; Kacheln ohne Bild bleiben trotzdem
            out = []
            for d in dashs[:MAX_DASHBOARDS]:
                if not isinstance(d, dict):
                    continue
                tgt = id_map.get(d.get("target"))
                try:
                    out.append(clean_dash({**d, "target": tgt}, {tgt} if tgt else set()))
                except ValueError:
                    pass
            if out:
                set_setting("dashboards", {"items": out})


def secure_files():
    """Konfiguration enthält Passwörter: nur für den eigenen Benutzer lesbar (Linux/Docker/Pi)."""
    if os.name != "posix":
        return
    try:
        os.chmod(os.path.dirname(os.path.abspath(DB_PATH)), 0o700)
    except OSError:
        pass
    for suffix in ("", "-wal", "-shm", "-journal"):
        try:
            os.chmod(DB_PATH + suffix, 0o600)
        except OSError:
            pass
