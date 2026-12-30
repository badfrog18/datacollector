"""Benutzer, Rollen, Anmeldung (lokal und Active Directory/LDAP), Sitzungen und Änderungsprotokoll.

Rollen:
  admin       – alles, inkl. Benutzer, Datenbanken, Benachrichtigung, Sicherung
  bearbeiter  – Verbindungen, Variablen, Verlauf und Ansichten
  betrachter  – nur die freigegebenen Ansichten auf der Seite /ansicht (Zeitraum frei wählbar)

Kommandozeile (Notfall, z. B. Passwort vergessen):
  python -m app.auth set-password <benutzer> <passwort> [admin|bearbeiter|betrachter]
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import sys
import threading
import time

from . import eventlog, store

log = logging.getLogger("datacollector.auth")

ROLES = ("admin", "bearbeiter", "betrachter")
ROLE_LABEL = {"admin": "Admin", "bearbeiter": "Bearbeiter", "betrachter": "Betrachter"}
RANK = {"betrachter": 1, "bearbeiter": 2, "admin": 3}
SESSION_S = float(os.environ.get("SESSION_HOURS", "12")) * 3600
PBKDF2_ITER = 600_000   # OWASP-Empfehlung für PBKDF2-HMAC-SHA256; ältere Hashes stellt login() um

# Notfall-/Alt-Zugang über Umgebungsvariablen (wie bis v0.15)
ENV_USER = os.environ.get("WEBUI_USER", "admin")
ENV_PASS = os.environ.get("WEBUI_PASSWORD", "")
# Token, mit dem sich das Windows-Fenster lokal ohne Passwort anmeldet (nur im selben Prozess bekannt)
def local_token() -> str:
    return os.environ.get("DATACOLLECTOR_LOCAL_TOKEN", "")


def same(a: str, b: str) -> bool:
    """Geheimnisse zeitkonstant vergleichen. Als Bytes, weil compare_digest bei Text mit Umlauten einen Fehler wirft."""
    return hmac.compare_digest(a.encode("utf-8", "surrogatepass"), b.encode("utf-8", "surrogatepass"))


# ---------- Passwörter ----------
def hash_pw(pw: str) -> str:
    """Passwort als PBKDF2 mit eigenem Salt; Verfahren und Runden stehen im Ergebnis, damit sie später
    änderbar sind."""
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, PBKDF2_ITER)
    return f"pbkdf2_sha256${PBKDF2_ITER}${salt.hex()}${dk.hex()}"


def check_pw(pw: str, stored: str) -> bool:
    """Passwort gegen den gespeicherten Hash prüfen, zeitkonstant. Ein unlesbarer Hash gilt als falsches
    Passwort."""
    try:
        algo, it, salt, dk = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(calc.hex(), dk)
    except Exception:
        return False


# Hash zu keinem Passwort. Wird gerechnet, wenn es den Benutzer nicht gibt: Sonst verriete die Antwortzeit, welche
# Namen es gibt.
_NO_HASH = f"pbkdf2_sha256${PBKDF2_ITER}${'00' * 16}${'00' * 32}"


def pw_outdated(stored: str) -> bool:
    """Hash mit weniger Runden als heute üblich (wird bei der nächsten Anmeldung neu berechnet)."""
    try:
        return int(stored.split("$")[1]) < PBKDF2_ITER
    except (IndexError, ValueError, AttributeError):
        return False


def pw_problem(pw: str) -> str | None:
    """Grund, warum das Passwort nicht angenommen wird, sonst None."""
    if len(pw or "") < 8:
        return "Passwort muss mindestens 8 Zeichen haben"
    return None


# ---------- Benutzer ----------
def _user_row(r):
    """Datenbankzeile in ein dict mit bool und Liste wandeln."""
    if not r:
        return None
    d = dict(r)
    d["enabled"] = bool(d["enabled"])
    d["views"] = json.loads(d.get("views") or "[]")
    return d


def public_user(u):
    """Felder eines Benutzers für die Oberfläche, ohne Passwort-Hash."""
    out = {k: u[k] for k in ("id", "username", "display", "role", "source", "enabled", "views", "last_login")}
    out["ad_checked"] = u.get("ad_checked")
    out["ad_block"] = u.get("ad_block") or ""
    return out


def list_users():
    with store._lock:
        return [_user_row(r) for r in store.db().execute("SELECT * FROM users ORDER BY username COLLATE NOCASE")]


def get_user(uid=None, username=None):
    """Benutzer über ID oder Name, None wenn es ihn nicht gibt."""
    with store._lock:
        if uid is not None:
            r = store.db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        else:
            r = store.db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    return _user_row(r)


def create_user(data):
    """Benutzer anlegen, liefert die ID. Prüfungen (Name, Passwort, Rolle) macht der Aufrufer."""
    with store._lock:
        cur = store.db().execute(
            "INSERT INTO users(username,display,pw_hash,role,source,enabled,views) VALUES(?,?,?,?,?,?,?)",
            (data["username"].strip(), data.get("display", ""), data.get("pw_hash", ""), data.get("role", "betrachter"),
             data.get("source", "lokal"), int(data.get("enabled", True)), json.dumps(data.get("views", []))))
        store.db().commit()
        return cur.lastrowid


def update_user(uid, data):
    """Nur die angegebenen Felder ändern. Sperren oder ein neues Passwort beendet alle Sitzungen des
    Benutzers. Bei Änderungen an Rechten sorgt store.durable() dafür, dass sie auch einen Stromausfall
    überstehen."""
    cols, vals = [], []
    for k in ("display", "pw_hash", "role", "enabled", "views", "last_login", "source", "lang", "ad_checked", "ad_block",
              "ad_login"):
        if k in data:
            v = data[k]
            if k == "views":
                v = json.dumps(v)
            if k == "enabled":
                v = int(bool(v))
            cols.append(f"{k}=?")
            vals.append(v)
    if not cols:
        return
    with store._lock:
        store.db().execute(f"UPDATE users SET {','.join(cols)} WHERE id=?", (*vals, uid))
        if data.get("enabled") is False or "pw_hash" in data:
            store.db().execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        store.db().commit()
        if any(k in data for k in ("pw_hash", "role", "enabled", "ad_block", "views")):
            store.durable()


def delete_user(uid):
    with store._lock:
        store.db().execute("DELETE FROM users WHERE id=?", (uid,))
        store.db().commit()
        store.durable()


def admin_count(exclude=None):
    """Anzahl aktiver Admins, optional ohne einen bestimmten. Verhindert, dass sich der letzte Admin selbst
    aussperrt."""
    return sum(1 for u in list_users() if u["role"] == "admin" and u["enabled"] and u["id"] != exclude)


def auth_active() -> bool:
    """Eingerichtet, sobald ein Benutzer existiert, WEBUI_PASSWORD gesetzt oder die Domänen-Anmeldung an ist.
    Vorher ist die Oberfläche gesperrt (nur Ersteinrichtung mit Code bzw. das eigene Windows-Fenster)."""
    if ENV_PASS:
        return True
    with store._lock:
        if store.db().execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return True
    return bool(ldap_settings().get("enabled"))


# ---------- Sitzungen ----------
def new_session(uid) -> str:
    """Sitzung anlegen und Token liefern. Gespeichert wird nur der Hash, eine kopierte Datenbank öffnet also
    keine Sitzung."""
    tok = secrets.token_urlsafe(32)
    with store._lock:
        now = time.time()
        store.db().execute("DELETE FROM sessions WHERE expires<?", (now,))
        store.db().execute("INSERT INTO sessions(token,user_id,expires,created) VALUES(?,?,?,?)",
                           (hashlib.sha256(tok.encode()).hexdigest(), uid, now + SESSION_S, now))
        store.db().commit()
    return tok


def session_user(tok):
    """Benutzer zu einem Sitzungs-Token oder None. Verlängert die Sitzung bei Nutzung."""
    if not tok:
        return None
    h = hashlib.sha256(tok.encode()).hexdigest()
    with store._lock:
        r = store.db().execute("SELECT user_id, expires, created FROM sessions WHERE token=?", (h,)).fetchone()
        if not r or r["expires"] < time.time():
            return None
    u = get_user(r["user_id"])
    if not u or not u["enabled"]:
        return None
    if u["source"] == "ad":
        # Domänenbenutzer: absolute Höchstdauer und Ergebnis der regelmäßigen Neuprüfung (adcheck)
        cfg = ldap_settings()
        max_s = float(cfg.get("session_max_h") or 0) * 3600
        if (max_s and time.time() - (r["created"] or 0) > max_s) or ad_denied(u, cfg):
            with store._lock:
                store.db().execute("DELETE FROM sessions WHERE token=?", (h,))
                store.db().commit()
            return None
    # gleitende Sitzung: bei Nutzung verlängern (höchstens einmal pro Minute schreiben)
    if r["expires"] - time.time() < SESSION_S - 60:
        with store._lock:
            store.db().execute("UPDATE sessions SET expires=? WHERE token=?", (time.time() + SESSION_S, h))
            store.db().commit()
    return u


def end_sessions(uid, before=None) -> int:
    """Alle Sitzungen eines Benutzers beenden (optional nur die vor einem Zeitpunkt begonnenen)."""
    with store._lock:
        if before is None:
            cur = store.db().execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        else:
            cur = store.db().execute("DELETE FROM sessions WHERE user_id=? AND created<?", (uid, before))
        store.db().commit()
        store.durable()
    return cur.rowcount


def recheck_active(cfg=None) -> bool:
    """Regelmäßige Neuprüfung der Domänenbenutzer: nur mit Dienstkonto möglich (ohne Benutzerpasswort)."""
    cfg = cfg or ldap_settings()
    return bool(cfg.get("enabled") and cfg.get("bind_user") and int(cfg.get("recheck_min") or 0) > 0)


def ad_denied(u, cfg=None) -> str | None:
    """Grund, warum ein Domänenbenutzer gerade keinen Zugang hat (Sitzung und API-Token), sonst None."""
    if not u or u.get("source") != "ad":
        return None
    cfg = cfg or ldap_settings()
    if not cfg.get("enabled"):
        return "Domänen-Anmeldung ist abgeschaltet"
    if u.get("ad_block"):
        return u["ad_block"]
    if recheck_active(cfg):
        since = float(store.get_setting("ad_recheck_since", 0) or 0)
        last = max(u.get("ad_checked") or 0, u.get("last_login") or 0, since)
        limit = int(cfg.get("recheck_min") or 0) * 60 + float(cfg.get("offline_grace_h") or 0) * 3600
        if time.time() - last > limit:
            return "Domäne seit der Kulanzzeit nicht erreichbar"
    return None


def end_session(tok):
    """Eine einzelne Sitzung beenden (Abmelden)."""
    if tok:
        with store._lock:
            store.db().execute("DELETE FROM sessions WHERE token=?", (hashlib.sha256(tok.encode()).hexdigest(),))
            store.db().commit()
            store.durable()


# Pseudo-Benutzer
def env_admin():
    """Notfall-Admin aus WEBUI_USER/WEBUI_PASSWORD, steht nicht in der Datenbank."""
    return {"id": 0, "username": ENV_USER, "display": "Notfall-Admin (WEBUI_PASSWORD)", "role": "admin",
            "source": "umgebung", "enabled": True, "views": [], "last_login": None}


def env_admin_user(password: str) -> dict:
    """Datensatz zum Notfall-Admin nach seiner Anmeldung: anlegen, wieder freischalten, Passwort nachziehen."""
    u = get_user(username=ENV_USER)
    if u is None:
        h = hash_pw(password)
        uid = create_user({"username": ENV_USER, "display": "Admin", "pw_hash": h, "role": "admin"})
        store.set_setting("env_admin", {"uid": uid, "hash": h})
        return get_user(uid)
    update_user(u["id"], {"role": "admin", "enabled": True})
    _mark_env_admin(u, password)
    return get_user(u["id"])


def _mark_env_admin(u: dict, password: str):
    """Merker für sync_env_admin() nachtragen: Datensätze aus v0.32 und früher haben keinen."""
    if not store.get_setting("env_admin", None) and u["source"] != "ad" and u["pw_hash"] and check_pw(password, u["pw_hash"]):
        store.set_setting("env_admin", {"uid": u["id"], "hash": u["pw_hash"]})


def sync_env_admin():
    """Beim Start: Der Datensatz des Notfall-Admins trägt das Passwort aus WEBUI_PASSWORD. Wurde es geändert oder
    entfernt, darf das alte nicht weiter gelten, außer es hat jemand in der Oberfläche ein eigenes gesetzt. Gibt es keinen
    anderen Admin, bleibt es, sonst käme niemand mehr hinein."""
    if ENV_USER and ENV_PASS and (own := get_user(username=ENV_USER)):
        _mark_env_admin(own, ENV_PASS)
    ref = store.get_setting("env_admin", None) or {}
    u = get_user(ref["uid"]) if ref.get("uid") else None
    if not u or u["pw_hash"] != ref.get("hash") or (ENV_PASS and check_pw(ENV_PASS, u["pw_hash"])):
        return
    if ENV_PASS and u["username"].lower() == ENV_USER.strip().lower():
        h = hash_pw(ENV_PASS)
        store.set_setting("env_admin", {"uid": u["id"], "hash": h})
        update_user(u["id"], {"pw_hash": h})
    elif ENV_PASS or any(x["role"] == "admin" and x["enabled"] and x["id"] != u["id"] and (x["pw_hash"] or x["source"] == "ad")
                         for x in list_users()):
        update_user(u["id"], {"pw_hash": ""})
        store.set_setting("env_admin", None)
        audit("System", "Passwort des Notfall-Admins entfernt", u["username"])
    else:
        log.warning("WEBUI_PASSWORD ist entfernt, das alte Passwort von „%s“ gilt weiter, weil es keinen anderen Admin gibt. "
                    "Bitte in der Oberfläche ändern.", u["username"])


# ---------- Ersteinrichtung ----------
_SETUP_CODE = ""


def setup_code_file() -> str:
    """Pfad der Datei mit dem Einrichtungscode, im Datenordner neben collector.db."""
    return os.path.join(os.path.dirname(os.path.abspath(store.DB_PATH)), "EINRICHTUNGSCODE.txt")


def announce_setup():
    """Beim Start ohne Benutzer: Einrichtungscode erzeugen, ins Log und in eine Datei im Datenordner schreiben."""
    global _SETUP_CODE
    if auth_active():
        try:
            os.remove(setup_code_file())
        except OSError:
            pass
        return
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    _SETUP_CODE = "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3))
    try:
        fd = os.open(setup_code_file(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(f"Einrichtungscode Datencollector: {_SETUP_CODE}\n"
                    "Im Browser die Oberfläche öffnen, Code eingeben und den ersten Admin anlegen.\n"
                    "Die Datei wird danach automatisch gelöscht.\n")
    except OSError:
        pass
    log.warning("=" * 60)
    log.warning("ERSTEINRICHTUNG: Noch kein Benutzer angelegt. Oberfläche im Browser öffnen,")
    log.warning("diesen Einrichtungscode eingeben und den ersten Admin anlegen:  %s", _SETUP_CODE)
    log.warning("=" * 60)


def check_setup_code(code: str) -> bool:
    """Einrichtungscode prüfen; ohne laufende Ersteinrichtung ist jeder Code falsch."""
    c = (code or "").strip().upper().replace(" ", "")
    return bool(_SETUP_CODE) and same(c, _SETUP_CODE)


def setup_done():
    """Ersteinrichtung abschließen: Code ungültig machen und Datei löschen."""
    global _SETUP_CODE
    _SETUP_CODE = ""
    try:
        os.remove(setup_code_file())
    except OSError:
        pass


def local_window_admin():
    """Benutzer des eigenen Windows-Fensters, das sich ohne Passwort über local_token() anmeldet."""
    return {"id": 0, "username": "Windows-Fenster", "display": "", "role": "admin", "source": "fenster",
            "enabled": True, "views": [], "last_login": None}


# ---------- Schutz gegen Passwort-Raten ----------
_FAILS: dict[str, list[float]] = {}
FAIL_MAX, FAIL_WINDOW, LOCK_S = 5, 300, 300
_FAIL_LOCK = threading.Lock()
FAIL_KEYS_MAX = 5000      # mehr Schlüssel (IPs/Namen) -> abgelaufene entfernen, notfalls die ältesten


def locked(key) -> float:
    """Restsperrzeit in s. Je Benutzername 5, je IP-Adresse 20 Fehlversuche in 5 min."""
    now = time.time()
    lst = [t for t in _FAILS.get(key, []) if now - t < FAIL_WINDOW]
    if lst:
        _FAILS[key] = lst
    else:
        _FAILS.pop(key, None)
        return 0
    limit = FAIL_MAX * 4 if key.startswith(("ip:", "basic:")) else FAIL_MAX
    return (lst[-1] + LOCK_S - now) if len(lst) >= limit else 0


def failed(key):
    """Fehlversuch merken. key ist z. B. „user:name“ oder „ip:adresse“."""
    _FAILS.setdefault(key, []).append(time.time())
    if len(_FAILS) > FAIL_KEYS_MAX:
        _prune_fails()


def _prune_fails():
    """Fehlversuche begrenzen, sonst könnte jemand mit vielen erfundenen Namen den Speicher füllen."""
    now = time.time()
    for k in [k for k, lst in _FAILS.items() if not lst or now - lst[-1] >= FAIL_WINDOW]:
        _FAILS.pop(k, None)
    if len(_FAILS) > FAIL_KEYS_MAX:   # alle noch aktiv: die mit dem ältesten letzten Versuch zuerst
        for k in sorted(_FAILS, key=lambda k: _FAILS[k][-1])[:len(_FAILS) - FAIL_KEYS_MAX]:
            _FAILS.pop(k, None)


def cleared(key):
    """Fehlversuche nach erfolgreicher Anmeldung vergessen."""
    _FAILS.pop(key, None)


def user_lock_key(username: str) -> str:
    """Sperrschlüssel je Benutzer, normalisiert wie die Anmeldung: DOMAENE\\ entfernen (_norm_name) und bei
    aktivem AD „@domäne“ abtrennen (wie ldap_authenticate). So zählen „D1\\admin“, „D2\\admin“ und
    „admin@firma.local“ auf denselben Zähler wie „admin“."""
    u = _norm_name(str(username or ""))
    try:
        cfg = ldap_settings()
    except Exception:
        cfg = {}
    if cfg.get("enabled"):
        u = _ldap_name(cfg, u)
    return "user:" + u.strip().lower()


# ---------- Anmeldung ----------
class LoginError(Exception):
    """Anmeldung abgelehnt; der Text wird dem Benutzer angezeigt. public ersetzt ihn auf der Anmeldeseite, wenn er
    Einzelheiten zum Server enthält (die stehen nur im Änderungsprotokoll)."""

    def __init__(self, text, public=None):
        super().__init__(text)
        self.public = public or text


class LoginLocked(Exception):
    """Zu viele Fehlversuche; wait = Restzeit in s."""

    def __init__(self, wait):
        super().__init__("Zu viele Fehlversuche")
        self.wait = wait


def is_env_admin(username: str, password: str) -> bool:
    """Notfall-Admin mit richtigem Passwort?"""
    return bool(ENV_PASS) and same(str(username).strip(), ENV_USER) and same(password, ENV_PASS)


def login_limited(username: str, password: str, ip_key: str):
    """login() mit Zählung der Fehlversuche je IP-Adresse und je Benutzer.

    Nach dem Rechnen wird die Sperre noch einmal geprüft: Viele gleichzeitige Versuche kamen sonst alle durch, bevor
    der erste gezählt war. Die Antwort ist dann für richtige und falsche Passwörter dieselbe.
    Der Notfall-Admin ist von der Sperre je Benutzername ausgenommen, sonst könnte jeder im Netz ihn mit falschen
    Passwörtern aussperren. Raten begrenzt bei ihm die Sperre je IP-Adresse."""
    ukey = user_lock_key(username)
    keys = (ip_key,) if is_env_admin(username, password) else (ip_key, ukey)

    def check():
        wait = max(locked(k) for k in keys)
        if wait:
            raise LoginLocked(wait)
    with _FAIL_LOCK:
        check()
    u = err = None
    try:
        u = login(username, password)
    except LoginError as e:
        err = e
    with _FAIL_LOCK:
        check()
        if err:
            failed(ip_key)
            failed(ukey)
        elif ukey in keys:   # der IP-Zähler bleibt stehen: ein gültiges Zweitkonto hebt die Sperre nicht auf
            cleared(ukey)
    if err:
        raise err
    return u


def _norm_name(username: str) -> str:
    """Benutzername ohne vorangestellte Domäne (Windows-Schreibweise mit Backslash)."""
    u = username.strip()
    if "\\" in u:          # DOMAENE\benutzer
        u = u.split("\\", 1)[1]
    return u


def login(username: str, password: str):
    """Prüft lokal, dann Notfall-Admin, dann Domäne. Gibt den Benutzer zurück oder wirft LoginError."""
    if not username or not password:
        raise LoginError("Benutzername und Passwort eingeben")
    try:
        (username + password).encode("utf-8")
    except UnicodeEncodeError:   # einzelnes Surrogat aus JSON, damit scheiterte sonst die Datenbank-Abfrage
        raise LoginError("Benutzername oder Passwort falsch") from None
    if is_env_admin(username, password):
        return env_admin()   # Notfall-Zugang hat Vorrang (z. B. Passwort vergessen)
    u = get_user(username=username.strip())
    if u and u["source"] == "lokal":
        if check_pw(password, u["pw_hash"] or _NO_HASH):
            if not u["enabled"]:   # erst nach dem Passwort, sonst erfährt jeder, dass es das Konto gibt
                raise LoginError("Benutzer ist gesperrt")
            upd = {"last_login": time.time()}
            if pw_outdated(u["pw_hash"]):
                upd["pw_hash"] = hash_pw(password)
            update_user(u["id"], upd)
            return u
        raise LoginError("Benutzername oder Passwort falsch")
    cfg = ldap_settings()
    if cfg.get("enabled"):
        info = ldap_authenticate(cfg, _norm_name(username), password)
        name = info["username"]
        u = get_user(username=name)
        if u and u["source"] == "lokal":
            raise LoginError("Benutzername oder Passwort falsch")
        if u and not u["enabled"]:
            raise LoginError("Benutzer ist gesperrt")
        now = time.time()
        if u:
            check_identity(u["id"], name, info.get("guid", ""))
            update_user(u["id"], {"role": info["role"], "display": info["display"], "last_login": now,
                                  "ad_checked": now, "ad_block": "", "ad_login": info.get("login") or ""})
        else:
            uid = create_user({"username": name, "display": info["display"], "role": info["role"], "source": "ad"})
            check_identity(uid, name, info.get("guid", ""))
            update_user(uid, {"last_login": now, "ad_checked": now, "ad_login": info.get("login") or ""})
        return get_user(username=name)
    check_pw(password, _NO_HASH)
    raise LoginError("Benutzername oder Passwort falsch")


# ---------- Active Directory / LDAP ----------
LDAP_DEFAULT = {
    "enabled": False,
    "server": "",                 # z. B. ldaps://dc01.firma.local oder dc01.firma.local
    "security": "ldaps",          # ldaps | starttls | keine
    "verify_tls": True,
    "domain": "",                 # UPN-Suffix, z. B. firma.local (Anmeldung als benutzer@firma.local)
    "base_dn": "",                # z. B. DC=firma,DC=local
    "bind_user": "",              # optional: Dienstkonto zum Suchen (DN oder benutzer@domain)
    "bind_password": "",
    "user_filter": "(&(objectClass=user)(sAMAccountName={user}))",
    "group_admin": "",            # Gruppenname oder DN
    "group_editor": "",
    "group_viewer": "",
    "default_role": "",           # Rolle für Domänenbenutzer ohne passende Gruppe ("" = kein Zugang)
    "session_max_h": 12,          # absolute Höchstdauer einer Sitzung von Domänenbenutzern (0 = nur gleitend)
    "recheck_min": 15,            # Konto, Gruppen und Rolle alle N min neu prüfen (nur mit Dienstkonto, 0 = aus)
    "offline_grace_h": 24,        # Domäne nicht erreichbar: so lange gelten Sitzungen/Tokens weiter, dann gesperrt
}


def ldap_settings():
    """Einstellungen der Domänen-Anmeldung, fehlende Werte aus LDAP_DEFAULT."""
    return {**LDAP_DEFAULT, **(store.get_setting("ldap", {}) or {})}


def _esc(v: str) -> str:
    """Eingabe für LDAP-Filter maskieren (Schutz gegen LDAP-Injection)."""
    from ldap3.utils.conv import escape_filter_chars
    return escape_filter_chars(v)


def _server(cfg):
    """ldap3-Server aus den Einstellungen. ldap3 wird erst hier geladen, weil es nur mit Domäne gebraucht
    wird."""
    import ssl
    from ldap3 import Server, Tls
    host = cfg["server"].strip()
    sec = cfg.get("security", "ldaps")
    ca = os.environ.get("LDAP_CA_FILE") or None   # eigenes Firmen-CA-Zertifikat (PEM)
    tls = Tls(validate=ssl.CERT_REQUIRED if cfg.get("verify_tls", True) else ssl.CERT_NONE,
              ca_certs_file=ca if ca and os.path.exists(ca) else None)
    if "://" not in host:
        host = ("ldaps://" if sec == "ldaps" else "ldap://") + host
    return Server(host, use_ssl=host.startswith("ldaps://"), tls=tls, get_info=None, connect_timeout=8)


def _bind(cfg, user, password):
    """Am Domänencontroller anmelden, liefert die offene Verbindung. Fehler kommen als verständlicher
    LoginError."""
    from ldap3 import Connection, SIMPLE
    from ldap3.core.exceptions import LDAPException
    conn = Connection(_server(cfg), user=user, password=password, authentication=SIMPLE,
                      receive_timeout=10, raise_exceptions=False, auto_referrals=False)
    try:
        if cfg.get("security") == "starttls" and not cfg["server"].strip().startswith("ldaps://"):
            conn.open()
            if not conn.start_tls():
                raise LoginError("STARTTLS fehlgeschlagen")
        ok = conn.bind()
    except LDAPException as e:
        if "CERTIFICATE_VERIFY_FAILED" in str(e):
            raise LoginError("Zertifikat des Domänencontrollers wird nicht vertraut. Firmen-CA als LDAP_CA_FILE angeben "
                             "oder (nur im internen Netz) „Zertifikat prüfen“ abschalten.") from e
        raise LoginError(f"Domänencontroller nicht erreichbar: {e}", "Domänencontroller nicht erreichbar") from e
    if not ok:
        res = conn.result or {}
        conn.unbind()
        if res.get("result") == 49:   # invalidCredentials
            raise LoginError("Benutzername oder Passwort falsch")
        raise LoginError(f"Anmeldung an der Domäne fehlgeschlagen: {res.get('description', '')} {res.get('message', '')}".strip(),
                         "Anmeldung an der Domäne fehlgeschlagen")
    return conn


def _group_dn(conn, cfg, name):
    """DN einer Gruppe; ein eingetragener DN bleibt, wie er ist, ein Name wird gesucht."""
    if not name:
        return None
    if "=" in name:
        return name
    conn.search(cfg["base_dn"], f"(&(|(objectClass=group)(objectClass=groupOfNames)(objectClass=groupOfUniqueNames))"
                                f"(|(cn={_esc(name)})(sAMAccountName={_esc(name)})))", attributes=["cn"], size_limit=2)
    return conn.entries[0].entry_dn if conn.entries else None


def _groups_of(conn, cfg, user_dn, depth=6):
    """Alle Gruppen (auch verschachtelt) über member=… – klappt mit AD und OpenLDAP."""
    seen, todo = set(), [user_dn]
    while todo and depth > 0:
        depth -= 1
        nxt = []
        for dn in todo:
            conn.search(cfg["base_dn"], f"(|(member={_esc(dn)})(uniqueMember={_esc(dn)}))", attributes=["cn"])
            for e in conn.entries:
                g = e.entry_dn
                if g.lower() not in seen:
                    seen.add(g.lower())
                    nxt.append(g)
        todo = nxt
    return seen


def _ldap_name(cfg: dict, username: str) -> str:
    """„benutzer@domäne“ -> „benutzer“, wenn die Domäne die eingestellte ist."""
    if cfg.get("domain") and username.lower().endswith("@" + cfg["domain"].lower()):
        return username.split("@")[0]
    return username


def ldap_authenticate(cfg, username, password, detail=False):
    """Benutzer an der Domäne anmelden und Rolle aus den Gruppen bestimmen. Mit detail (Test in den
    Einstellungen) kommt der Stand auch ohne passende Gruppe zurück, statt abzulehnen."""
    if not cfg.get("server") or not cfg.get("base_dn"):
        raise LoginError("Domänen-Anmeldung: Server und Basis-DN eintragen")
    username = _ldap_name(cfg, username)
    flt = (cfg.get("user_filter") or LDAP_DEFAULT["user_filter"]).replace("{user}", _esc(username))
    attrs = ATTRS
    if cfg.get("bind_user"):
        # Dienstkonto sucht den Benutzer, dann Anmeldung mit dessen DN
        svc = _bind(cfg, cfg["bind_user"], cfg.get("bind_password", ""))
        svc.search(cfg["base_dn"], flt, attributes=attrs, size_limit=2)
        if not svc.entries:
            svc.unbind()
            raise LoginError("Benutzername oder Passwort falsch")
        entry = svc.entries[0]
        _bind(cfg, entry.entry_dn, password).unbind()
        conn = svc
    else:
        if not cfg.get("domain"):
            raise LoginError("Domänen-Anmeldung: Domäne (z. B. firma.local) oder Dienstkonto eintragen")
        conn = _bind(cfg, f"{username}@{cfg['domain']}", password)
        conn.search(cfg["base_dn"], flt, attributes=attrs, size_limit=2)
        if not conn.entries:
            conn.unbind()
            raise LoginError("Benutzer im Verzeichnis nicht gefunden (Basis-DN/Filter prüfen)")
        entry = conn.entries[0]
    try:
        out = _evaluate(conn, cfg, entry, username)
    finally:
        conn.unbind()
    if out["disabled"]:
        raise LoginError("Domänenkonto ist deaktiviert")
    if out["expired"]:
        raise LoginError("Domänenkonto ist abgelaufen")
    if detail:
        return out
    if out["role"] is None:
        raise LoginError("Keine Berechtigung: Benutzer ist in keiner der eingetragenen Gruppen")
    return out


ATTRS = ["cn", "displayName", "sAMAccountName", "uid", "userAccountControl", "accountExpires", "pwdLastSet",
         "pwdAccountLockedTime", "nsAccountLock", "shadowExpire",   # OpenLDAP (ppolicy), 389 DS/FreeIPA, posixAccount
         "objectGUID", "entryUUID"]   # eindeutige Kennung des Kontos
_FILETIME_NEVER = (0, 0x7FFFFFFFFFFFFFFF)


def _filetime(v) -> float | None:
    """AD-Zeitwert (FILETIME, 100 ns seit 1601, oder schon datetime) -> Unix-Zeit; 0/„nie“ -> None."""
    import datetime as _dt
    if v is None or v == "":
        return None
    if isinstance(v, _dt.datetime):
        if v.year <= 1601 or v.year >= 9999:
            return None
        return (v if v.tzinfo else v.replace(tzinfo=_dt.timezone.utc)).timestamp()
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    if n in _FILETIME_NEVER or n < 0:
        return None
    return n / 1e7 - 11644473600


def _zero_time(v) -> bool:
    """pwdLastSet = 0: „Benutzer muss Kennwort bei der nächsten Anmeldung ändern“ (vom Admin zurückgesetzt)."""
    import datetime as _dt
    if isinstance(v, _dt.datetime):
        return v.year <= 1601
    try:
        return v is not None and v != "" and int(v) == 0
    except (TypeError, ValueError):
        return False


def _locked(raw) -> bool:
    """Vom Admin gesperrtes Konto in anderen Verzeichnissen als AD. Die ppolicy-Sperre zählt nur mit dem festen Wert für
    „dauerhaft“: Eine zeitweise Sperre nach falschen Passwörtern könnte sonst jeder auslösen."""
    return str(raw("nsAccountLock") or "").lower() == "true" or str(raw("pwdAccountLockedTime") or "").startswith("000001010000")


def _shadow_expired(v) -> bool:
    """shadowExpire: Ablaufdatum in Tagen seit 1970, -1 = nie."""
    try:
        return 0 <= int(v) <= time.time() // 86400
    except (TypeError, ValueError):
        return False


def _guid(v) -> str:
    return v.hex() if isinstance(v, (bytes, bytearray)) else str(v or "")


def check_identity(uid: int, name: str, guid: str) -> None:
    """Hat inzwischen ein anderes Konto diesen Namen (altes gelöscht, Name neu vergeben), dürfen dessen API-Tokens und
    Sitzungen nicht wieder gelten. Verglichen wird die Kennung des Verzeichnisses, beim ersten Mal wird sie gemerkt."""
    if not guid:
        return
    known = store.get_setting("ad_ids", {}) or {}
    old = known.get(str(uid))
    if old == guid:
        return
    if old:
        with store._lock:
            n = store.db().execute("DELETE FROM api_tokens WHERE user_id=?", (uid,)).rowcount
            store.db().commit()
        end_sessions(uid)
        audit("System", "API-Tokens gelöscht", f"{name}: anderes Domänenkonto mit gleichem Namen ({n})")
    store.set_setting("ad_ids", {**known, str(uid): guid})


def _account_name(entry) -> str:
    """Kontoname des Verzeichniseintrags (AD: sAMAccountName, OpenLDAP: uid)."""
    for a in ("sAMAccountName", "uid"):
        if a in entry and entry[a].value not in (None, [], ""):
            return str(entry[a].value)
    return ""


def _evaluate(conn, cfg, entry, username, resolved=None):
    """Konto- und Gruppenstand eines gefundenen Verzeichniseintrags (für Anmeldung und Neuprüfung)."""
    def raw(a):
        return entry[a].value if a in entry and entry[a].value not in (None, []) else None
    try:
        uac = int(raw("userAccountControl") or 0)
    except (TypeError, ValueError):
        uac = 0
    exp = _filetime(raw("accountExpires"))
    groups = _groups_of(conn, cfg, entry.entry_dn)
    if resolved is None:
        resolved = {}
    role = None
    for r, key in (("admin", "group_admin"), ("bearbeiter", "group_editor"), ("betrachter", "group_viewer")):
        if r not in resolved:
            resolved[r] = _group_dn(conn, cfg, cfg.get(key, ""))
        dn = resolved[r]
        if dn and dn.lower() in groups and (role is None or RANK[r] > RANK[role]):
            role = r
    if role is None and cfg.get("default_role") in ROLES:
        role = cfg["default_role"]

    def val(a):
        v = raw(a)
        return str(v) if v is not None else ""
    return {"username": val("sAMAccountName") or val("uid") or username, "display": val("displayName") or val("cn"),
            "login": username,   # so wurde der Eintrag über den Benutzerfilter gefunden (für die Neuprüfung)
            "role": role, "dn": entry.entry_dn, "disabled": bool(uac & 2) or _locked(raw),
            "expired": bool(exp and exp < time.time()) or _shadow_expired(raw("shadowExpire")),
            "guid": _guid(raw("objectGUID") or raw("entryUUID")), "pwd_last_set": _filetime(raw("pwdLastSet")),
            "pwd_must_change": _zero_time(raw("pwdLastSet")),
            "groups": sorted(groups), "group_dns": dict(resolved)}


def ldap_service_conn(cfg):
    """Verbindung mit dem Dienstkonto (für die Neuprüfung). Wirft LoginError, wenn nicht möglich."""
    if not cfg.get("bind_user"):
        raise LoginError("Kein Dienstkonto eingetragen")
    if not cfg.get("server") or not cfg.get("base_dn"):
        raise LoginError("Domänen-Anmeldung: Server und Basis-DN eintragen")
    return _bind(cfg, cfg["bind_user"], cfg.get("bind_password", ""))


def ldap_lookup(conn, cfg, username, resolved=None, login=None):
    """Benutzer per Dienstkonto nachschlagen -> Stand wie _evaluate oder None (nicht mehr vorhanden).
    Verbindungsfehler werfen ldap3-Ausnahmen bzw. LoginError (Aufrufer wertet als „nicht erreichbar“).

    Gesucht wird wie bei der Anmeldung über den Benutzerfilter, und zwar mit dem Namen, mit dem sich der
    Benutzer zuletzt angemeldet hat (`login`, z. B. die E-Mail-Adresse bei einem Filter auf mail). Der Filter
    bleibt damit wirksam (auch Einschränkungen wie memberOf). Gewertet wird nur der Eintrag, dessen Kontoname
    zum gespeicherten Benutzer passt – nie ein fremder Treffer."""
    names = [n for n in dict.fromkeys([login or "", username]) if n]
    for name in names:
        flt = (cfg.get("user_filter") or LDAP_DEFAULT["user_filter"]).replace("{user}", _esc(name))
        ok = conn.search(cfg["base_dn"], flt, attributes=ATTRS, size_limit=5)
        res = conn.result or {}
        if not ok and res.get("result") not in (0, 4, 32, None):   # 4 = sizeLimit, 32 = noSuchObject
            raise LoginError(f"Suche fehlgeschlagen: {res.get('description', '')}")
        for entry in list(conn.entries):
            acct = _account_name(entry)
            if not acct or acct.lower() == username.lower():
                return _evaluate(conn, cfg, entry, name, resolved)
    return None


# ---------- Ansichten ----------
def _view_row(r):
    d = dict(r)
    d["items"] = json.loads(d["items"] or "[]")
    d["split"] = bool(d["split"])
    d["shared"] = bool(d["shared"])
    return d


def list_views():
    with store._lock:
        return [_view_row(r) for r in store.db().execute("SELECT * FROM views ORDER BY name COLLATE NOCASE")]


def get_view(vid):
    """Eine Ansicht oder None."""
    with store._lock:
        r = store.db().execute("SELECT * FROM views WHERE id=?", (vid,)).fetchone()
    return _view_row(r) if r else None


def save_view(data, vid=None):
    """Ansicht anlegen oder mit vid ändern, liefert die ID."""
    vals = (data["name"].strip(), data.get("target"), json.dumps(data.get("items", [])), int(data.get("range_s", 86400)),
            int(bool(data.get("split", True))), int(bool(data.get("shared", True))), data.get("period") or "")
    with store._lock:
        if vid:
            store.db().execute("UPDATE views SET name=?,target=?,items=?,range_s=?,split=?,shared=?,period=? WHERE id=?", (*vals, vid))
        else:
            vid = store.db().execute("INSERT INTO views(name,target,items,range_s,split,shared,period) VALUES(?,?,?,?,?,?,?)", vals).lastrowid
        store.db().commit()
    return vid


def delete_view(vid):
    with store._lock:
        store.db().execute("DELETE FROM views WHERE id=?", (vid,))
        store.db().commit()


def views_for(user):
    """Ansichten, die der Benutzer sehen darf: ab Bearbeiter alle, Betrachter nur geteilte und zugewiesene."""
    vs = list_views()
    if RANK.get(user["role"], 0) >= RANK["bearbeiter"]:
        return vs
    mine = set(user.get("views") or [])
    return [v for v in vs if v["shared"] or v["id"] in mine]


# ---------- Änderungsprotokoll ----------
def _storable(s) -> str:
    """Einzelne Surrogate (aus JSON) ersetzen, SQLite kann sie nicht speichern."""
    return str(s).encode("utf-8", "replace").decode("utf-8")


# Einträge, die jeder ohne Anmeldung bzw. jeder Betrachter beliebig oft auslösen kann. Jede Gruppe bekommt nur einen
# Teil des Protokolls, sonst ließen sich damit die Einträge über Änderungen verdrängen.
_AUDIT_GROUPS = (("Anmeldung fehlgeschlagen", "Basic-Auth gesperrt (zu viele Fehlversuche)"),
                 ("Sprache geändert", "eigenes Passwort geändert"))
_AUDIT_SHARE = 4   # höchstens ein Viertel je Gruppe


def _trim_audit(keep: int, action: str | None = None):
    """Älteste Einträge über der Höchstzahl löschen (Aufrufer hält die Sperre). Gezählt werden Einträge, nicht
    Nummern: Durch die Gruppen haben die Nummern Lücken."""
    for grp in _AUDIT_GROUPS:
        if action is None or action in grp:
            q = ",".join("?" * len(grp))
            store.db().execute(f"DELETE FROM audit WHERE action IN ({q}) AND id <= (SELECT id FROM audit WHERE action IN ({q}) "
                               "ORDER BY id DESC LIMIT 1 OFFSET ?)", (*grp, *grp, max(1, keep // _AUDIT_SHARE)))
    store.db().execute("DELETE FROM audit WHERE id <= (SELECT id FROM audit ORDER BY id DESC LIMIT 1 OFFSET ?)", (keep,))


def audit(username, action, detail=""):
    """Eintrag im Änderungsprotokoll. Ein Fehler hier darf die eigentliche Aktion nicht verhindern."""
    try:
        with store._lock:
            store.db().execute("INSERT INTO audit(ts,username,action,detail) VALUES(?,?,?,?)",
                               (time.time(), _storable(username), action, _storable(detail[:500])))
            _trim_audit(eventlog.keep()["audit_max"], action)
            store.db().commit()
    except Exception:
        log.exception("Änderungsprotokoll")


def prune_audit():
    """Aufbewahrung des Änderungsprotokolls durchsetzen (stündlich und nach einer Änderung der Einstellung)."""
    k = eventlog.keep()
    with store._lock:
        if k["audit_days"]:
            store.db().execute("DELETE FROM audit WHERE ts < ?", (time.time() - k["audit_days"] * 86400,))
        _trim_audit(k["audit_max"])
        store.db().commit()


def list_audit(limit=300):
    """Letzte Einträge des Änderungsprotokolls, neueste zuerst."""
    with store._lock:
        return [dict(r) for r in store.db().execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))]


def _scan_audit(top: int):
    """Alle Einträge bis zur Nummer top, neueste zuerst, seitenweise gelesen."""
    from .logexport import PAGE
    while True:
        with store._lock:
            rows = store.db().execute("SELECT * FROM audit WHERE id <= ? ORDER BY id DESC LIMIT ?", (top, PAGE)).fetchall()
        yield from rows
        if len(rows) < PAGE:
            return
        top = rows[-1]["id"] - 1


def export_audit(fmt: str, version: str, tz: str = "", lang: str = "de"):
    """Ganzes Änderungsprotokoll als XML oder Text, in Blöcken."""
    from . import i18n, logexport
    c = logexport.Clock(tz)
    with store._lock:
        n, top, user = store.db().execute("SELECT COUNT(*), MAX(id), MAX(LENGTH(username)) FROM audit").fetchone()
        actions = [r[0] for r in store.db().execute("SELECT DISTINCT action FROM audit")]
    rows = _scan_audit(top or 0)
    if fmt == "xml":
        return logexport.xml("audit", version, c, n, ((r["id"], [
            ("time", c.iso(r["ts"])), ("user", r["username"]), ("action", r["action"]), ("detail", r["detail"] or None)]) for r in rows))
    width = [logexport.TIME_WIDTH, user or 0, max((len(i18n.tr(a, lang)) for a in actions), default=0)]
    return logexport.txt("Änderungsprotokoll", version, c, lang, ("Zeit", "Benutzer", "Aktion", "Details"), width,
                         ([c.text(r["ts"]), r["username"], i18n.tr(r["action"], lang), r["detail"]] for r in rows))


# ---------- Kommandozeile ----------
def _cli(argv):
    if len(argv) >= 3 and argv[0] == "set-password":
        name, pw = argv[1], argv[2]
        role = argv[3] if len(argv) > 3 else "admin"
        if role not in ROLES:
            print("Rolle muss admin, bearbeiter oder betrachter sein")
            return 2
        if pw_problem(pw):
            print(pw_problem(pw))
            return 2
        u = get_user(username=name)
        if u:
            update_user(u["id"], {"pw_hash": hash_pw(pw), "role": role, "enabled": True, "source": "lokal"})
            print(f"Passwort von „{name}“ gesetzt, Rolle {ROLE_LABEL[role]}.")
        else:
            create_user({"username": name, "pw_hash": hash_pw(pw), "role": role})
            print(f"Benutzer „{name}“ angelegt, Rolle {ROLE_LABEL[role]}.")
        audit("Kommandozeile", "Passwort gesetzt", name)
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
