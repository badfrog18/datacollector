"""WebUI + REST-API des Datencollectors."""
from __future__ import annotations

import asyncio
import base64
import contextvars
import csv
import io
import json
import logging
import math
import os
import re
import secrets
import sys
import time
from datetime import datetime
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route
from pydantic import BaseModel, Field as PField

from . import adcheck, auth, diag, secretutil, store, updates, usage
from .collector import browse_connection, check_variables, manager, test_connection
from .plugins import REGISTRY, load_plugins
from .targets import TARGET_TYPES, targets
from . import notify
from . import condition as condition_mod
from . import alarms as alarms_mod
from . import anomaly as anomaly_mod
from . import collector as collector_mod
from . import backup
from . import remote_backup
from . import retention
from . import internal_db
from . import report as report_mod
from . import dashboard as dash_mod
from . import dash_data
from . import dash_images
from . import i18n
from . import meter as meter_mod
from . import devtemplates
from . import units
from . import targets as targets_mod
from . import health as health_mod
from . import apitokens
from . import api_v1

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("datacollector")
diag.install_log_handler()
STATIC = os.path.join(os.path.dirname(__file__), "static")
VERSION = "0.30.0"


@asynccontextmanager
async def lifespan(app):
    load_plugins()
    store.db()
    # InfluxDB aus Umgebungsvariablen anlegen, solange noch kein Ziel existiert
    if not store.list_targets() and os.environ.get("INFLUX_URL"):
        store.create_target({"name": "InfluxDB", "type": "influxdb", "enabled": True,
                             "params": {k: os.environ.get(f"INFLUX_{k.upper()}", "") for k in ("url", "token", "org", "bucket")}})
    internal_db.seed()   # Neuinstallation: interne Datenbank als Ziel vorschlagen
    targets.reload()
    manager.start_all()
    monitor.start()
    store.secure_files()
    auth.announce_setup()
    updates.start(VERSION)
    backup.start(VERSION)
    remote_backup.start()
    retention.start()
    usage.start()
    report_mod.start(VERSION)
    adcheck.start()
    log.info("Datencollector %s gestartet", VERSION)
    yield
    backup.stop()
    remote_backup.stop()
    retention.stop()
    usage.stop()
    report_mod.stop()
    adcheck.stop()
    manager.stop_all()
    targets.stop_all()


app = FastAPI(title="Datencollector", version=VERSION, lifespan=lifespan, docs_url=None, redoc_url=None)


def _json_safe(x):
    """NaN/±unendlich als Text, damit die Fehlermeldung selbst gültiges JSON bleibt."""
    if isinstance(x, float) and not math.isfinite(x):
        return str(x)
    if isinstance(x, dict):
        return {k: _json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_json_safe(v) for v in x]
    return x


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    # Standard-Handler gibt die abgelehnte Eingabe zurück; bei NaN/Infinity scheitert dessen JSON -> HTTP 500
    return JSONResponse(status_code=422, content={"detail": _json_safe(jsonable_encoder(exc.errors()))})


def _monitor_states():
    out = {}
    names = {c["id"]: c["name"] for c in store.list_connections()}
    db_warn = float(notify.get_cfg().get("db_warn_pct") or 0)
    for cid, st in manager.status().items():
        if st.get("running"):
            out[f"c{cid}"] = (f"Verbindung „{names.get(cid, cid)}“", st.get("state") == "fehler", st.get("error"))
    for tid, st in targets.status().items():
        if st.get("enabled"):
            out[f"t{tid}"] = (f"Datenbank „{st['name']}“", st.get("ok") is False, st.get("last_error"))
            warn = targets_mod.buffer_settings()["warn_pct"]
            pct = st.get("buffer_pct") or 0
            out[f"b{tid}"] = (f"Puffer für „{st['name']}“", pct >= warn,
                              f"zu {pct:.0f} % gefüllt ({st.get('buffer_mb', 0)} von {st.get('buffer_limit_mb', 0):.0f} MB). "
                              + ("Der freie Speicherplatz begrenzt den Puffer. " if st.get("buffer_disk_limited") else "") +
                              "Ist der Puffer voll, werden die ältesten Werte verworfen.")
            full = usage.full_state(st["name"], st.get("usage"), db_warn, f"s{tid}" in monitor.since)
            if full:
                out[f"s{tid}"] = full
    sp = targets_mod.buffer_space()
    free, reserve = sp["disk_free_mb"], sp["disk_reserve_mb"]
    out["disk"] = ("Speicherplatz im Datenordner", free is not None and free < 2 * reserve,
                   f"Nur noch {free} MB frei. Unter {reserve} MB nimmt der Puffer bei einem Datenbank-Ausfall "
                   "keine weiteren Werte auf die Festplatte.")
    err = backup.last_error()
    out["backup"] = ("Automatische Konfig-Sicherung", bool(err), err)
    rerr = remote_backup.last_error()
    out["backup_remote"] = ("Zusätzliches Sicherungsziel", bool(rerr), rerr)
    tnames = {t["id"]: t["name"] for t in store.list_targets()}
    rerrs = retention.last_errors()
    for tid, name in tnames.items():
        out[f"r{tid}"] = (f"Verdichtung für „{name}“", tid in rerrs, rerrs.get(tid))
    return out


def _monitor_values():
    """Aktuelle Werte für die Grenzwert-Alarme: (werte, vids laufender Verbindungen, anzeigenamen)."""
    values, running, names, unit_of = {}, set(), {}, {}
    status = manager.status()
    for c in store.list_connections():
        st = status.get(c["id"]) or {}
        for v in store.list_variables(c["id"]):
            names[v["id"]] = f"{v['name']} ({c['name']})"
            if _unit_of(v):
                unit_of[v["id"]] = _unit_of(v)
            if st.get("running") and v.get("enabled"):
                running.add(v["id"])
                e = (st.get("values") or {}).get(str(v["id"]))
                if e:
                    values[v["id"]] = e
    return values, running, names, unit_of


monitor = notify.Monitor(_monitor_states, _monitor_values)
collector_mod.VALUE_HOOKS.append(monitor.anomaly.observe)   # Schaltspiele exakt zählen

# ---------- Anmeldung und Rechte ----------
COOKIE = "dc_session"
LOCAL_COOKIE = "dc_local"
PUBLIC_PATHS = {"/health", "/metrics", "/api/i18n", "/login", "/api/login", "/api/login-info", "/einrichtung", "/api/setup", "/local-login", "/favicon.ico",
                "/manifest.webmanifest", "/sw.js"}
# Betrachter: nur Ansichten
VIEWER_OK = [("GET", r"/ansicht"), ("GET", r"/api/me"), ("PUT", r"/api/me/lang"), ("POST", r"/api/logout"), ("PUT", r"/api/me/password"),
             ("GET", r"/api/views"), ("POST", r"/api/views/\d+/history"),
             ("GET", r"/dashboard"), ("GET", r"/api/dashboards"), ("GET", r"/api/dashboards/[0-9a-f]{8}/live"),
             ("POST", r"/api/dashboards/[0-9a-f]{8}/spark"), ("GET", r"/api/dashboards/images/[0-9a-f]{16}")]
# nur Admin
ADMIN_ONLY = [("*", r"/api/users.*"), ("*", r"/api/auth/.*"), ("GET", r"/api/audit"),
              ("POST", r"/api/targets.*"), ("PUT", r"/api/targets/.*"), ("DELETE", r"/api/targets/.*"),
              ("*", r"/api/notify.*"), ("PUT", r"/api/buffer"), ("GET", r"/api/export"), ("POST", r"/api/import"),
              ("*", r"/api/web-access"), ("*", r"/api/update.*"), ("*", r"/api/backups.*"),
              ("*", r"/api/monitoring.*"), ("*", r"/api/tokens.*"),
              ("POST", r"/api/reports"), ("DELETE", r"/api/reports/[^/]+"), ("POST", r"/api/reports/[^/]+/send")]
# Aufrufe, die nur lesen, obwohl sie POST sind (nicht ins Änderungsprotokoll)
READ_POSTS = [r"/api/history", r"/api/history/consumption", r"/api/views/\d+/history", r"/api/connections/\d+/test", r"/api/connections/\d+/browse",
              r"/api/connections/\d+/check-addresses",
              r"/api/targets/test", r"/api/notify/test", r"/api/auth/ldap/test", r"/api/login", r"/api/logout",
              r"/api/connections/\d+/ets-import", r"/api/connections/\d+/diagnose", r"/api/connections/diagnose",
              r"/api/backups/remote/test", r"/api/targets/\d+/retention/preview", r"/api/reports/render",
              r"/api/dashboards/[^/]+/spark", r"/mcp"]   # /mcp: Konfig-Werkzeuge prüfen Schreibrecht und protokollieren selbst
# Davon darf ein API-Token mit Umfang "read" nur aufrufen, was wirklich nur liest. Tests (Verbindung, Datenbank,
# Benachrichtigung, Sicherungsziel) gehören nicht dazu: sie bauen Verbindungen zu frei wählbaren Adressen auf,
# verschicken Nachrichten oder legen beim Ziel etwas an (Testpunkt, Tabelle, Testdatei).
TOKEN_READ_POSTS = [r"/api/history", r"/api/history/consumption", r"/api/views/\d+/history", r"/api/dashboards/[^/]+/spark",
                    r"/api/reports/render", r"/api/targets/\d+/retention/preview", r"/api/logout", r"/mcp"]
# Größte Anfrage: ohne Anmeldung erreichbare Aufrufe (Anmeldung, Ersteinrichtung) bzw. alle übrigen
# (größter Upload: Sicherung mit 64 MB)
MAX_PUBLIC_BODY = 64 * 1024
MAX_BODY = 70 * 1024 * 1024


def _match(rules, method, path):
    return any((m == "*" or m == method) and re.fullmatch(rx, path) for m, rx in rules)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def _from_browser(request: Request) -> bool:
    """Anfrage kommt aus einem Browser (Seite, unser JavaScript oder fremde Webseite).

    Browser merken sich Basic-Zugangsdaten (aus älteren Versionen) und schicken sie bei jeder Anfrage
    automatisch mit. Würden diese gelten, wäre Abmelden wirkungslos und fremde Seiten könnten mit
    den gespeicherten Daten Änderungen auslösen. Basic-Anmeldung gilt deshalb nur für Skripte.
    """
    h = request.headers
    return bool(h.get("x-dc") or h.get("origin") or h.get("referer") or h.get("sec-fetch-mode")
                or "text/html" in h.get("accept", ""))


# Mit API-Token nicht erreichbar: Tokens/Benutzer verwalten, eigenes Passwort (kein Weg zu dauerhaftem Vollzugriff).
# Ebenso Sicherungen herunterladen, hochladen, wiederherstellen und das zusätzliche Sicherungsziel ändern: die
# Sicherung enthält alle Passwörter und die Benutzer, ein Wiederherstellen ersetzt die Benutzer. Mit Token bleiben
# nur Liste (GET /api/backups), Stand des zusätzlichen Ziels (GET /api/backups/remote) und „Jetzt sichern“.
TOKEN_DENY = [("*", r"/api/tokens.*"), ("*", r"/api/users.*"), ("PUT", r"/api/me/password"), ("*", r"/api/auth/.*"),
              ("GET", r"/api/backups/(?!remote$)[^/]+"), ("POST", r"/api/backups/.+"), ("PUT", r"/api/backups/.+"),
              ("DELETE", r"/api/backups/.+")]


# Android-App: Die WebView schickt das Token als Cookie (nur für den gekoppelten Server gesetzt, HttpOnly),
# weil das JavaScript der Seiten keinen Authorization-Kopf mitschickt. Anders als ein Bearer-Kopf kommt ein
# Cookie automatisch mit, daher gelten dafür die Browser-Regeln (X-DC + Origin-Prüfung bei Änderungen).
APP_COOKIE = "dc_app"


def _token_user(request: Request, tok: str | None = None, via: str = "bearer"):
    """Authorization: Bearer dct_… (bzw. App-Cookie) -> Benutzer mit "_token" oder None (Fehlversuche sperren die IP)."""
    if tok is None:
        tok = health_mod.bearer(request.headers.get("authorization", ""))
    if not apitokens.looks_like(tok):
        return None
    key = f"token:{_client_ip(request)}"
    if auth.locked(key):
        return None
    r = apitokens.check(tok, _client_ip(request))
    if not r:
        # Echtes Token eines gesperrten Benutzers ist kein Rateversuch: sonst sperrt ein Skript mit so einem
        # Token alle anderen Token-Zugriffe von derselben Adresse (z. B. hinter einem Reverse-Proxy).
        if not apitokens.known(tok):
            auth.failed(key)
        return None
    auth.cleared(key)
    u, info = r
    return {**u, "_token": {**info, "via": via}}


def _current_user(request: Request):
    if auth.local_token() and _client_ip(request) in ("127.0.0.1", "::1") and \
            secrets.compare_digest(request.cookies.get(LOCAL_COOKIE, ""), auth.local_token()):
        return auth.local_window_admin()
    u = auth.session_user(request.cookies.get(COOKIE))
    if u:
        return u
    u = _token_user(request)
    if u:
        return u
    app_tok = request.cookies.get(APP_COOKIE)
    if app_tok:
        u = _token_user(request, app_tok, via="app")
        if u:
            return u
    hdr = request.headers.get("authorization", "")
    if hdr.lower().startswith("basic ") and not _from_browser(request):  # nur für Skripte/API-Zugriffe
        try:
            name, _, pw = base64.b64decode(hdr[6:]).decode().partition(":")
        except Exception:
            return None
        # IP- und Benutzer-Zähler wie bei /api/login. Der IP-Zähler wird bei Erfolg NICHT gelöscht: sonst
        # setzt ein gültiges Zweitkonto (z. B. Betrachter) das Raten auf andere Konten immer wieder zurück.
        ip = _client_ip(request)
        ip_key, user_key = f"basic:{ip}", auth.user_lock_key(name)
        if auth.locked(ip_key) or auth.locked(user_key):
            return None
        try:
            u = auth.login(name, pw)
            auth.cleared(user_key)
            return u
        except auth.LoginError:
            auth.failed(ip_key)
            auth.failed(user_key)
            if auth.locked(ip_key) or auth.locked(user_key):
                _basic_lock_log(ip, name)
    return None


_BASIC_LOGGED: dict[str, float] = {}


def _basic_lock_log(ip: str, name: str):
    """Sperre nach Basic-Auth-Fehlversuchen protokollieren, höchstens einmal je IP und Sperrzeit."""
    now = time.time()
    if now - _BASIC_LOGGED.get(ip, 0) < auth.LOCK_S:
        return
    if len(_BASIC_LOGGED) > 1000:
        _BASIC_LOGGED.clear()
    _BASIC_LOGGED[ip] = now
    log.warning("Basic-Auth: zu viele Fehlversuche von %s (zuletzt Benutzer %r) – gesperrt für %d min",
                ip, str(name)[:60], auth.LOCK_S // 60)
    try:
        auth.audit(str(name)[:60] or "?", "Basic-Auth gesperrt (zu viele Fehlversuche)", ip)
    except Exception:
        pass


AUDIT_TEXT = [
    (r"/api/connections", "Verbindung angelegt"), (r"/api/connections/bulk-update", "Verbindungen gemeinsam geändert"),
    (r"/api/connections/\d+", "Verbindung geändert/gelöscht"), (r"/api/connections/\d+/(start|stop)", "Verbindung gestartet/gestoppt"),
    (r"/api/connections/\d+/variables.*", "Variablen geändert"), (r"/api/variables/\d+", "Variable geändert/gelöscht"),
    (r"/api/variables/\d+/meter-reset", "Zähler-Bereinigung neu begonnen"),
    (r"/api/targets.*", "Datenbank geändert"), (r"/api/notify.*", "Benachrichtigung geändert"),
    (r"/api/targets/\d+/retention/confirm", "Aufbewahrung/Verdichtung bestätigt (verdichtet und löscht alte Werte)"),
    (r"/api/targets/\d+/retention/run", "Verdichtung gestartet"),
    (r"/api/buffer", "Puffer geändert"), (r"/api/import", "Konfiguration eingespielt"),
    (r"/api/users.*", "Benutzer geändert"), (r"/api/auth/.*", "Domänen-Anmeldung geändert"),
    (r"/api/auth/ldap/recheck", "Neuprüfung der Domänenbenutzer gestartet"),
    (r"/api/views.*", "Ansicht geändert"), (r"/api/me/password", "eigenes Passwort geändert"), (r"/api/me/lang", "Sprache geändert"),
    (r"/api/web-access", "Web-Zugang geändert"), (r"/api/update/install", "Update installiert"),
    (r"/api/update/settings", "Update-Suche geändert"),
    (r"/api/backups", "Sicherung erstellt"), (r"/api/backups/[^/]+", "Sicherung gelöscht"),
    (r"/api/backups/settings", "Sicherungs-Einstellungen geändert"), (r"/api/backups/upload", "Sicherung hochgeladen"),
    (r"/api/backups/[^/]+/restore", "Konfiguration aus Sicherung wiederhergestellt"),
    (r"/api/backups/remote", "Zusätzliches Sicherungsziel geändert"),
    (r"/api/backups/remote/sync", "Sicherungen zum zusätzlichen Ziel übertragen"),
    (r"/api/monitoring", "Überwachungszugang geändert"), (r"/api/monitoring/token", "Überwachungs-Token erzeugt bzw. gelöscht"),
    (r"/api/reports", "Bericht gespeichert"), (r"/api/reports/[^/]+", "Bericht gelöscht"),
    (r"/api/reports/[^/]+/send", "Bericht gesendet"),
    (r"/api/dashboards", "Dashboard gespeichert"), (r"/api/dashboards/[^/]+", "Dashboard gelöscht"),
    (r"/api/dashboards/images", "Dashboard-Bild hochgeladen"),
    (r"/api/tokens", "API-Token angelegt"), (r"/api/tokens/\d+", "API-Token widerrufen"),
    (r"/api/connections/\d+/device-template", "Gerätevorlage aus Verbindung gespeichert"),
    (r"/api/device-templates/[^/]+", "Gerätevorlage geändert/gelöscht"),
    (r"/api/device-templates/import", "Gerätevorlage importiert"),
    (r"/api/connections/\d+/reload-symbols", "Symboltabelle neu laden angefordert"),
]


def _audit_text(path):
    for rx, t in reversed(AUDIT_TEXT):
        if re.fullmatch(rx, path):
            return t
    return "Änderung"


ALLOWED_HOSTS = [h.strip().lower() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()]
SEC_HEADERS = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
}


def _host_ok(request: Request) -> bool:
    if not ALLOWED_HOSTS:
        return True
    host = (request.headers.get("host") or "").lower().rsplit(":", 1)[0].strip("[]")
    return host in ALLOWED_HOSTS or host in ("127.0.0.1", "localhost", "::1")


def _origin_ok(request: Request) -> bool:
    """Ändernde Aufrufe nur von der eigenen Seite (Origin bzw. Referer muss zum Host passen)."""
    from urllib.parse import urlparse
    src = request.headers.get("origin") or request.headers.get("referer")
    if not src:
        return True   # Skripte/curl senden keinen Origin; Browser bei POST immer
    if src == "null":
        return False
    return urlparse(src).netloc.lower() == (request.headers.get("host") or "").lower()


@app.middleware("http")
async def auth_mw(request: Request, call_next):
    resp = await _auth_mw(request, call_next)
    for k, v in SEC_HEADERS.items():
        resp.headers.setdefault(k, v)
    if _is_https(request):   # nur über HTTPS (direkt oder hinter Reverse-Proxy); über HTTP ignorieren Browser den Kopf
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    if request.url.path.startswith("/api/") or request.url.path in ("/health", "/metrics"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


async def _auth_mw(request: Request, call_next):
    path, method = request.url.path, request.method
    if not _host_ok(request):
        return JSONResponse({"detail": "Unbekannter Hostname (ALLOWED_HOSTS)"}, status_code=400)
    if method not in ("GET", "HEAD", "OPTIONS") and not _origin_ok(request):
        return JSONResponse({"detail": "Anfrage von fremder Seite abgelehnt"}, status_code=403)
    if method not in ("GET", "HEAD", "OPTIONS"):
        # Größe begrenzen, bevor der Rumpf gelesen wird (sonst füllt eine riesige Anfrage den Arbeitsspeicher).
        # Ohne Anmeldung erreichbare Aufrufe brauchen Content-Length; der Webserver liest nie mehr als angegeben.
        clen = request.headers.get("content-length", "")
        public = path in PUBLIC_PATHS
        if public and not clen.isdigit():
            return JSONResponse({"detail": "Content-Length fehlt"}, status_code=411)
        if clen.isdigit() and int(clen) > (MAX_PUBLIC_BODY if public else MAX_BODY):
            return JSONResponse({"detail": "Anfrage zu groß"}, status_code=413)
    if path in PUBLIC_PATHS or path.startswith("/static/"):
        return await call_next(request)
    user = await run_in_threadpool(_current_user, request)
    if user is None:
        setup = not await run_in_threadpool(auth.auth_active)
        if path.startswith("/api/") or path == "/mcp":
            return JSONResponse({"detail": "Ersteinrichtung nötig" if setup else "Bitte anmelden", "setup": setup}, status_code=401,
                                headers={"WWW-Authenticate": "Bearer"} if path == "/mcp" else None)
        from urllib.parse import quote
        return RedirectResponse("/einrichtung" if setup else "/login?next=" + quote(path), status_code=303)
    role = user["role"]
    if role == "betrachter" and not _match(VIEWER_OK, method, path):
        if path == "/":
            return RedirectResponse("/ansicht", status_code=303)
        return JSONResponse({"detail": "Keine Berechtigung (Betrachter)"}, status_code=403)
    if role == "bearbeiter" and _match(ADMIN_ONLY, method, path):
        return JSONResponse({"detail": "Keine Berechtigung (nur Admin)"}, status_code=403)
    tok = user.get("_token")
    if tok:
        if _match(TOKEN_DENY, method, path):
            return JSONResponse({"detail": "Mit API-Token nicht erlaubt"}, status_code=403)
        if tok["scope"] != "write" and method not in ("GET", "HEAD", "OPTIONS") \
                and not any(re.fullmatch(rx, path) for rx in TOKEN_READ_POSTS):
            return JSONResponse({"detail": "API-Token ist nur lesend"}, status_code=403)
    # CSRF-Schutz: ändernde Aufrufe aus dem Browser brauchen den Kopf X-DC (fremde Seiten können ihn nicht setzen).
    # Bearer-Tokens schickt ein Browser nie von selbst mit, daher wie Skripte behandeln.
    script = bool(tok and tok.get("via") != "app") or (request.headers.get("authorization", "").lower().startswith("basic ") and not _from_browser(request))
    if method not in ("GET", "HEAD", "OPTIONS") and not script and request.headers.get("x-dc") != "1":
        return JSONResponse({"detail": "Anfrage abgelehnt (X-DC fehlt)"}, status_code=403)
    request.state.user = user
    _db_request_ctx(user)
    resp = await call_next(request)
    if method in ("POST", "PUT", "DELETE") and resp.status_code < 400 and not any(re.fullmatch(rx, path) for rx in READ_POSTS):
        who = user["username"] + (f" (Token „{tok['name']}“)" if tok else "")
        await run_in_threadpool(auth.audit, who, _audit_text(path), f"{method} {path}")
    return resp


def _user(request: Request):
    u = getattr(request.state, "user", None)
    if u is None:
        raise HTTPException(401, "Bitte anmelden")
    return u


# ---------- Ersteinrichtung ----------
class SetupIn(BaseModel):
    code: str
    username: str
    password: str
    display: str = ""


@app.post("/api/setup")
async def api_setup(s_: SetupIn, request: Request):
    """Ersten Admin anlegen. Nur solange es keinen Benutzer gibt, und nur mit dem Einrichtungscode aus dem Log."""
    if await run_in_threadpool(auth.auth_active):
        raise HTTPException(400, "Die Einrichtung ist bereits abgeschlossen – bitte anmelden")
    key = f"setup:{_client_ip(request)}"
    if auth.locked(key):
        raise HTTPException(429, "Zu viele Fehlversuche. Bitte in 5 min erneut versuchen.")
    if not auth.check_setup_code(s_.code):
        auth.failed(key)
        raise HTTPException(400, "Einrichtungscode falsch. Er steht im Protokoll (Log) des Collectors.")
    name = s_.username.strip()
    if not name or any(ch in name for ch in "\\/@ "):
        raise HTTPException(400, "Benutzername ohne Leerzeichen, \\, / und @ eingeben")
    if auth.pw_problem(s_.password):
        raise HTTPException(400, auth.pw_problem(s_.password))
    uid = auth.create_user({"username": name, "display": s_.display, "pw_hash": auth.hash_pw(s_.password), "role": "admin"})
    auth.setup_done()
    auth.audit(name, "Ersteinrichtung: Admin angelegt", _client_ip(request))
    resp = JSONResponse({"ok": True})
    resp.set_cookie(COOKIE, auth.new_session(uid), httponly=True, samesite="lax", max_age=int(auth.SESSION_S),
                    secure=_is_https(request))
    return resp


def _is_https(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


@app.get("/einrichtung")
def setup_page():
    return FileResponse(os.path.join(STATIC, "einrichtung.html"), headers={"Cache-Control": "no-cache"})


class LoginIn(BaseModel):
    username: str
    password: str


@app.post("/api/login")
async def api_login(li: LoginIn, request: Request):
    ip = _client_ip(request)
    ukey = auth.user_lock_key(li.username)
    for key in (f"ip:{ip}", ukey):
        wait = auth.locked(key)
        if wait:
            raise HTTPException(429, f"Zu viele Fehlversuche. Bitte in {int(wait // 60) + 1} min erneut versuchen.")
    try:
        u = await run_in_threadpool(auth.login, li.username, li.password)
    except auth.LoginError as e:
        auth.failed(f"ip:{ip}")
        auth.failed(ukey)
        await run_in_threadpool(auth.audit, li.username.strip()[:60] or "?", "Anmeldung fehlgeschlagen", f"{ip}: {e}")
        raise HTTPException(401, str(e))
    # IP-Zähler bleibt stehen (läuft nach 5 min ab): ein gültiges Zweitkonto hebt die Sperre nicht auf
    auth.cleared(ukey)
    if u["id"] == 0:  # Notfall-Admin aus WEBUI_PASSWORD: Datensatz anlegen bzw. wieder freischalten
        ex = auth.get_user(username=u["username"])
        if ex is None:
            uid = auth.create_user({"username": u["username"], "display": "Admin", "pw_hash": auth.hash_pw(li.password), "role": "admin"})
            u = auth.get_user(uid)
        else:
            auth.update_user(ex["id"], {"role": "admin", "enabled": True})
            u = auth.get_user(ex["id"])
    tok = auth.new_session(u["id"])
    await run_in_threadpool(auth.audit, u["username"], "Anmeldung", ip)
    resp = JSONResponse({"ok": True, "role": u["role"], "home": "/ansicht" if u["role"] == "betrachter" else "/"})
    resp.set_cookie(COOKIE, tok, httponly=True, samesite="lax", secure=_is_https(request), max_age=int(auth.SESSION_S))
    return resp


@app.get("/api/login-info")
def login_info():
    return {"ldap": bool(auth.ldap_settings().get("enabled"))}


@app.post("/api/logout")
def api_logout(request: Request):
    auth.end_session(request.cookies.get(COOKIE))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE)
    resp.delete_cookie(LOCAL_COOKIE)
    return resp


@app.get("/local-login")
def local_login(request: Request, t: str = ""):
    """Windows-Fenster: meldet sich mit dem nur im Programm bekannten Schlüssel an."""
    resp = RedirectResponse("/", status_code=303)
    if auth.local_token() and t and _client_ip(request) in ("127.0.0.1", "::1") and secrets.compare_digest(t, auth.local_token()):
        resp.set_cookie(LOCAL_COOKIE, t, httponly=True, samesite="strict")
    return resp


@app.get("/api/me")
def api_me(request: Request):
    u = _user(request)
    return {"user": auth.public_user(u), "role": u["role"], "role_label": auth.ROLE_LABEL[u["role"]],
            "auth_active": auth.auth_active(), "ldap": bool(auth.ldap_settings().get("enabled")),
            "windows": sys.platform == "win32", "version": VERSION,
            "can_change_password": u["source"] == "lokal" and u["id"] != 0 and not u.get("_token"), "lang": u.get("lang") or "",
            "app": (u.get("_token") or {}).get("via") == "app"}   # Android-App: kein Abmelden-Knopf


@app.get("/api/i18n")
def api_i18n():
    """Vorhandene Sprachen (öffentlich, auch für Anmeldeseite)."""
    return {"languages": i18n.languages(), "source": i18n.SOURCE}


class LangIn(BaseModel):
    lang: str = PField(pattern=r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")


@app.put("/api/me/lang")
def set_own_lang(l_: LangIn, request: Request):
    u = _user(request)
    if l_.lang not in i18n.languages():
        raise HTTPException(400, "Unbekannte Sprache")
    if u["id"]:
        auth.update_user(u["id"], {"lang": l_.lang})
    return {"ok": True}


class PwChange(BaseModel):
    old: str
    new: str


@app.put("/api/me/password")
def change_own_pw(p_: PwChange, request: Request):
    u = _user(request)
    if u["source"] != "lokal" or not u["id"]:
        raise HTTPException(400, "Das Passwort dieses Kontos wird hier nicht verwaltet")
    if not auth.check_pw(p_.old, u["pw_hash"]):
        raise HTTPException(400, "Bisheriges Passwort falsch")
    if auth.pw_problem(p_.new):
        raise HTTPException(400, auth.pw_problem(p_.new))
    auth.update_user(u["id"], {"pw_hash": auth.hash_pw(p_.new)})
    tok = auth.new_session(u["id"])
    resp = JSONResponse({"ok": True})
    resp.set_cookie(COOKIE, tok, httponly=True, samesite="lax", max_age=int(auth.SESSION_S), secure=_is_https(request))
    return resp


# ---------- Benutzerverwaltung (Admin) ----------
class UserIn(BaseModel):
    username: str = ""
    display: str = ""
    password: str = ""
    role: str = "betrachter"
    enabled: bool = True
    views: list[int] = []


@app.get("/api/users")
def users_list():
    return {"users": [auth.public_user(u) for u in auth.list_users()],
            "views": [{"id": v["id"], "name": v["name"], "shared": v["shared"]} for v in auth.list_views()],
            "env_admin": bool(auth.ENV_PASS)}


@app.post("/api/users")
def users_create(u: UserIn, request: Request):
    name = u.username.strip()
    if not name or any(ch in name for ch in "\\/@ "):
        raise HTTPException(400, "Benutzername ohne Leerzeichen, \\, / und @ eingeben")
    if u.role not in auth.ROLES:
        raise HTTPException(400, "Unbekannte Rolle")
    if auth.get_user(username=name):
        raise HTTPException(400, "Benutzer existiert bereits")
    if auth.pw_problem(u.password):
        raise HTTPException(400, auth.pw_problem(u.password))
    first = not auth.auth_active()
    if first and u.role != "admin":
        raise HTTPException(400, "Der erste Benutzer muss ein Admin sein – sonst kommt niemand mehr in die Einstellungen")
    uid = auth.create_user({"username": name, "display": u.display, "pw_hash": auth.hash_pw(u.password),
                            "role": u.role, "enabled": u.enabled, "views": u.views})
    out = {"id": uid, "login_required": first}
    resp = JSONResponse(out)
    if first:
        auth.setup_done()
    return resp


@app.put("/api/users/{uid}")
def users_update(uid: int, u: UserIn, request: Request):
    ex = auth.get_user(uid)
    if not ex:
        raise HTTPException(404, "Benutzer nicht gefunden")
    data = {"display": u.display, "enabled": u.enabled, "views": u.views}
    if ex["source"] == "lokal":
        if u.role not in auth.ROLES:
            raise HTTPException(400, "Unbekannte Rolle")
        data["role"] = u.role
        if u.password:
            if auth.pw_problem(u.password):
                raise HTTPException(400, auth.pw_problem(u.password))
            data["pw_hash"] = auth.hash_pw(u.password)
    losing_admin = ex["role"] == "admin" and (data.get("role", "admin") != "admin" or not u.enabled)
    if losing_admin and not auth.admin_count(exclude=uid) and not auth.ENV_PASS:
        raise HTTPException(400, "Mindestens ein aktiver Admin muss bleiben")
    auth.update_user(uid, data)
    return {"ok": True}


@app.delete("/api/users/{uid}")
def users_delete(uid: int, request: Request):
    ex = auth.get_user(uid)
    if not ex:
        raise HTTPException(404, "Benutzer nicht gefunden")
    if ex["role"] == "admin" and not auth.admin_count(exclude=uid) and not auth.ENV_PASS:
        raise HTTPException(400, "Der letzte Admin kann nicht gelöscht werden")
    if ex["id"] == _user(request).get("id"):
        raise HTTPException(400, "Das eigene Konto kann nicht gelöscht werden")
    auth.delete_user(uid)
    return {"ok": True}


@app.get("/api/audit")
def audit_list(limit: int = 300):
    return auth.list_audit(min(max(limit, 1), 5000))


# ---------- Domänen-Anmeldung (Admin) ----------
class LdapIn(BaseModel):
    enabled: bool = False
    server: str = ""
    security: str = "ldaps"
    verify_tls: bool = True
    domain: str = ""
    base_dn: str = ""
    bind_user: str = ""
    bind_password: str = ""
    user_filter: str = ""
    group_admin: str = ""
    group_editor: str = ""
    group_viewer: str = ""
    default_role: str = ""
    session_max_h: int = PField(12, ge=0, le=720)
    recheck_min: int = PField(15, ge=0, le=1440)
    offline_grace_h: int = PField(24, ge=0, le=720)


def _ldap_merge(l: LdapIn):
    d = l.model_dump()
    if d["bind_password"] == SECRET:
        old = auth.ldap_settings()
        if any(str(d.get(k, "")).strip() != str(old.get(k, "")).strip() for k in ("server", "security", "verify_tls")):
            raise HTTPException(400, "Server bzw. Verschlüsselung geändert – bitte das Passwort des Dienstkontos neu eingeben")
        d["bind_password"] = old.get("bind_password", "")
    if d["security"] not in ("ldaps", "starttls", "keine"):
        raise HTTPException(400, "Verschlüsselung: ldaps, starttls oder keine")
    if d["default_role"] not in ("", *auth.ROLES):
        raise HTTPException(400, "Unbekannte Standardrolle")
    d["user_filter"] = d["user_filter"].strip() or auth.LDAP_DEFAULT["user_filter"]
    if "{user}" not in d["user_filter"]:
        raise HTTPException(400, "Der Benutzerfilter muss {user} enthalten")
    if 0 < d["recheck_min"] < 5:
        raise HTTPException(400, "Neuprüfung: 0 (aus) oder 5 bis 1440 Minuten")
    return d


def _ldap_state():
    cfg = auth.ldap_settings()
    st = dict(adcheck.state)
    st["enabled"] = bool(cfg.get("enabled"))
    st["active"] = auth.recheck_active(cfg)
    st["no_service_account"] = bool(cfg.get("enabled") and not cfg.get("bind_user"))
    st["blocked_users"] = [u["username"] for u in auth.list_users() if u["source"] == "ad" and u.get("ad_block")]
    return st


@app.get("/api/auth/ldap")
def ldap_get():
    d = auth.ldap_settings()
    d["bind_password"] = SECRET if d.get("bind_password") else ""
    d["recheck_state"] = _ldap_state()
    return d


@app.put("/api/auth/ldap")
def ldap_put(l: LdapIn):
    d = _ldap_merge(l)
    if d["enabled"]:
        if not d["server"] or not d["base_dn"]:
            raise HTTPException(400, "Server und Basis-DN eintragen")
        if not auth.admin_count() and not auth.ENV_PASS:
            raise HTTPException(400, "Zuerst einen lokalen Admin anlegen (Rückfallebene, falls die Domäne nicht erreichbar ist)")
    was = auth.recheck_active()
    store.set_setting("ldap", d)
    if auth.recheck_active(d) and not was:
        # Kulanzzeit beginnt frühestens jetzt (sonst wären Tokens bis zur ersten Prüfung gesperrt)
        store.set_setting("ad_recheck_since", time.time())
    adcheck.kick()
    return {"ok": True}


@app.post("/api/auth/ldap/recheck")
async def ldap_recheck():
    """Domänenbenutzer sofort neu prüfen (Konto, Gruppen, Rolle)."""
    await run_in_threadpool(adcheck.run_once)
    return _ldap_state()


class LdapTest(BaseModel):
    settings: LdapIn
    username: str
    password: str


@app.post("/api/auth/ldap/test")
async def ldap_test(t: LdapTest):
    cfg = _ldap_merge(t.settings)
    try:
        info = await run_in_threadpool(auth.ldap_authenticate, cfg, t.username.split("\\")[-1].strip(), t.password, True)
    except auth.LoginError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    return {"ok": True, **info}


# ---------- Web-Zugang im Netzwerk (Windows) ----------
class WebAccess(BaseModel):
    enabled: bool = False
    port: int = PField(8090, ge=1, le=65535)
    https: bool = True


@app.get("/api/web-access")
def web_access_get():
    return {**{"enabled": False, "port": 8090, "https": True}, **(store.get_setting("web_access", {}) or {}),
            "windows": sys.platform == "win32"}


@app.put("/api/web-access")
def web_access_put(w: WebAccess):
    if w.enabled and not auth.auth_active():
        raise HTTPException(400, "Zuerst einen Admin-Benutzer anlegen – ohne Anmeldung wird kein Netzwerkzugang geöffnet")
    store.set_setting("web_access", w.model_dump())
    return {"ok": True, "restart": True}


# ---------- Modelle ----------
class ConnectionIn(BaseModel):
    name: str
    type: str
    enabled: bool = False
    interval_s: float = PField(5, ge=0.1)
    measurement: str = ""
    tags: dict[str, str] = {}
    params: dict[str, Any] = {}
    targets: list[int] = []
    write: dict[str, Any] = {}   # {"mode": "immer"|"aenderung", "deadband": 0.5, "heartbeat_s": 900}


class TargetIn(BaseModel):
    name: str
    type: str
    enabled: bool = True
    params: dict[str, Any] = {}


class MeterIn(BaseModel):
    """Zähler-Einstellungen einer Variable (leere Art = kein Zähler)."""
    kind: str = PField("", pattern=r"^(|strom_bezug|strom_einspeisung|wasser|gas|waerme|sonstige)$")
    unit: str = PField("", max_length=12, pattern=r"^[^<>&\"']*$")
    rollover: float = PField(0, ge=0, le=1e18)          # Überlauf bei (0 = keiner)
    max_per_h: float = PField(0, ge=0, le=1e12)         # max. plausibler Verbrauch je Stunde (0 = keine Prüfung)
    ignore_zero: bool = True
    stichtag: str = PField("01-01", pattern=r"^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$")


class VariableIn(BaseModel):
    name: str
    enabled: bool = True
    measurement: str = ""
    tags: dict[str, str] = {}
    scale: float = PField(1, allow_inf_nan=False, ge=-1e15, le=1e15)
    offset: float = PField(0, allow_inf_nan=False, ge=-1e15, le=1e15)
    params: dict[str, Any] = {}
    write: dict[str, Any] = {}   # leer = wie Verbindung
    meter: MeterIn = MeterIn()
    unit: str = PField("", max_length=units.MAX_LEN, pattern=units.PATTERN)   # W, kWh, °C … (seit v0.24)
    interval_s: float = PField(0, ge=0, le=store.MAX_INTERVAL_S)   # 0 = wie Verbindung (seit v0.28)


def _var_data(v: VariableIn, update: bool = False) -> dict:
    """Variable speichern: Einheit und Zähler-Einheit gleich halten.

    Ältere Oberflächen/Skripte kennen „unit“ nicht und schicken die Einheit nur beim Zähler mit."""
    data = v.model_dump()
    if "unit" not in v.model_fields_set:
        if "meter" in v.model_fields_set and v.meter.unit:
            data["unit"] = v.meter.unit
        elif update:
            data.pop("unit")
    if "unit" in data:
        data["unit"] = data["unit"].strip()
    if update and "write" not in v.model_fields_set:
        data.pop("write")  # ältere Oberflächen/Skripte: Schreibmodus nicht überschreiben
    if update and "meter" not in v.model_fields_set:
        data.pop("meter")
    if update and "interval_s" not in v.model_fields_set:
        data.pop("interval_s")  # ältere Oberflächen/Skripte: eigenes Intervall nicht zurücksetzen
    if "meter" in data and "unit" in data:
        data["meter"]["unit"] = data["unit"] if data["meter"].get("kind") else ""
    return data


SECRET = secretutil.SECRET


def _mask(conn):
    conn = dict(conn)
    cls = REGISTRY.get(conn["type"])
    if cls:
        p = dict(conn["params"])
        for f in cls.connection_fields:
            if f.type == "password" and p.get(f.key):
                p[f.key] = SECRET
            elif f.key == secretutil.HEADERS_KEY and p.get(f.key):
                p[f.key] = secretutil.mask_headers(p[f.key])
        conn["params"] = p
    return conn


def _mask_target(t):
    t = dict(t)
    cls = TARGET_TYPES.get(t["type"])
    if cls:
        t["params"] = {k: (SECRET if v and any(f.key == k and f.type == "password" for f in cls.fields) else v)
                       for k, v in t["params"].items()}
    return t


def _merge_secrets(new_params, old_params):
    try:
        return secretutil.merge(new_params, old_params)
    except secretutil.SecretReuseError as e:
        raise HTTPException(400, str(e))


def _validate(c: ConnectionIn):
    if c.type not in REGISTRY:
        raise HTTPException(400, f"Unbekannter Verbindungstyp {c.type}")
    try:
        _check_write(c.write)
    except ValueError as e:
        raise HTTPException(400, str(e))
    for f in REGISTRY[c.type].connection_fields:
        if f.required and not str(c.params.get(f.key, "")).strip():
            raise HTTPException(400, f"Feld '{f.label}' fehlt")


def _is_sql_source(conn_type: str) -> bool:
    from .plugins._sql import SqlPlugin
    cls = REGISTRY.get(conn_type)
    return bool(cls and issubclass(cls, SqlPlugin))


def _sql_guard(request: Request, conn_type: str):
    """SQL-Abfragen als Quelle (beliebiges SQL mit den Rechten des DB-Benutzers) nur für Admins."""
    if _is_sql_source(conn_type) and _user(request)["role"] != "admin":
        raise HTTPException(403, "SQL-Abfragen als Quelle darf nur ein Admin anlegen oder ändern")


def _check_var(conn_type: str, params: dict, write: dict | None = None):
    """Plugin-eigene Prüfung der Variablen-Parameter (z. B. Formel-Syntax), dazu die Aufzeichnungs-Bedingung."""
    cls = REGISTRY.get(conn_type)
    if cls:
        cls.validate_variable(params or {})
    _check_write(write)


def _check_write(write: dict | None, patch: bool = False):
    """Schreibmodus prüfen: mode immer/aenderung, Totzone und Pflicht-Schreibabstand als endliche Zahl,
    Bedingung mit gültiger Formel-Syntax. Sonst landeten beliebige Texte in der Datenbank und in der
    Oberfläche. Leer/None heißt „nicht gesetzt“ (bei patch=True: Schlüssel entfernen)."""
    if write is None:
        return
    if not isinstance(write, dict):
        raise ValueError("Schreibmodus: Objekt erwartet")
    if write.get("mode") not in (None, "", "immer", "aenderung"):
        raise ValueError("Schreibmodus: „immer“ oder „aenderung“ erwartet")
    for k, label, hi in (("deadband", "Totzone", math.inf), ("heartbeat_s", "Spätestens schreiben nach (s)", 10 ** 7)):
        x = write.get(k)
        if x in (None, ""):
            continue
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not 0 <= x <= hi:
            raise ValueError(f"{label}: Zahl ab 0 erwartet" + (f" (höchstens {hi})" if hi != math.inf else ""))
    cond = write.get("condition")
    if cond in (None, ""):
        return
    if not isinstance(cond, str):
        raise ValueError("Bedingung muss Text sein")
    try:
        condition_mod.validate(cond)
    except ValueError as e:
        raise ValueError(f"Bedingung: {e}") from None


def _conn_or_404(cid):
    c = store.get_connection(cid)
    if not c:
        raise HTTPException(404, "Verbindung nicht gefunden")
    return c


# ---------- API ----------
def _monitor_access(request: Request) -> bool:
    """Details von /health und /metrics: Einstellung "offen", gültiges Bearer-Token oder angemeldet (Admin/Bearbeiter)."""
    if health_mod.settings()["access"] == "open":
        return True
    token = health_mod.bearer(request.headers.get("authorization", ""))
    if apitokens.looks_like(token):    # API-Token eines Admins/Bearbeiters gilt auch hier
        u = _token_user(request)
        return bool(u) and u["role"] in ("admin", "bearbeiter")
    if token:
        key = f"monitor:{_client_ip(request)}"
        if auth.locked(key):
            return False
        if health_mod.token_ok(token):
            auth.cleared(key)
            return True
        auth.failed(key)
        return False
    u = _current_user(request)
    return bool(u) and u["role"] in ("admin", "bearbeiter")


def _health_data():
    conns, tgts = manager.diagnostics(), targets.diagnostics()
    return conns, tgts, diag.system_info(VERSION)


@app.get("/health")
def health(request: Request, details: bool = False):
    """Für Docker-HEALTHCHECK, Unraid, Uptime Kuma: 200 bei ok/degraded, 503 bei fail.
    Ohne Zugriffsrecht nur der Gesamtzustand; mit ?details=1 zusätzlich je Verbindung/Datenbank."""
    conns, tgts, system = _health_data()
    h = health_mod.evaluate(conns, tgts, system)
    out = {"ok": h["status"] != "fail", "status": h["status"]}
    if details:
        if not _monitor_access(request):
            return JSONResponse({"detail": "Details nur mit Token (Authorization: Bearer …) oder freigegebenem Zugriff"},
                                status_code=401, headers={"WWW-Authenticate": "Bearer"})
        out.update(version=VERSION, uptime_s=system.get("uptime_s"), reasons=h["reasons"], components=h["components"])
    return JSONResponse(out, status_code=503 if h["status"] == "fail" else 200)


@app.get("/metrics")
def metrics(request: Request):
    """Prometheus-Textformat (Version 0.0.4)."""
    if not _monitor_access(request):
        return Response("Unauthorized: Authorization: Bearer <Token> nötig\n", status_code=401, media_type="text/plain",
                        headers={"WWW-Authenticate": "Bearer"})
    conns, tgts, system = _health_data()
    return Response(health_mod.metrics(VERSION, conns, tgts, system), media_type="text/plain; version=0.0.4; charset=utf-8")


class MonitoringIn(BaseModel):
    access: str = PField("token", pattern="^(token|open)$")


@app.get("/api/monitoring")
def monitoring_get():
    return health_mod.public_settings()


@app.put("/api/monitoring")
def monitoring_put(m: MonitoringIn):
    health_mod.set_access(m.access)
    return health_mod.public_settings()


@app.post("/api/monitoring/token")
def monitoring_token():
    """Neues Token; wird nur in dieser Antwort im Klartext geliefert."""
    return {"token": health_mod.new_token(), **health_mod.public_settings()}


@app.delete("/api/monitoring/token")
def monitoring_token_delete():
    health_mod.delete_token()
    return health_mod.public_settings()


# ---------- API-Tokens (Admin) ----------
class TokenIn(BaseModel):
    name: str = PField(min_length=1, max_length=80)
    user_id: int
    scope: str = PField("read", pattern="^(read|write)$")
    days: int | None = PField(None, ge=1, le=apitokens.MAX_DAYS)


@app.get("/api/tokens")
def tokens_list():
    return {"tokens": apitokens.list_tokens(),
            "users": [{"id": u["id"], "username": u["username"], "role": u["role"], "enabled": u["enabled"]}
                      for u in auth.list_users()]}


@app.post("/api/tokens")
def tokens_create(t: TokenIn):
    """Neues Token; der Klartext steht nur in dieser Antwort."""
    try:
        token, entry = apitokens.create(t.user_id, t.name, t.scope, t.days)
    except apitokens.TokenError as e:
        raise HTTPException(400, str(e))
    return {"token": token, **entry}


@app.delete("/api/tokens/{tid}")
def tokens_delete(tid: int):
    if not apitokens.revoke(tid):
        raise HTTPException(404, "Token nicht gefunden")
    return {"ok": True}


@app.get("/api/plugins")
def plugins():
    out = [cls.describe() for cls in REGISTRY.values()]
    own = [t["name"] for t in devtemplates.list_templates() if t["family"] == "modbus"]
    for p in out:   # eigene Modbus-Vorlagen in der Auswahl „Gerätevorlage“ anbieten
        p["templates"] = devtemplates.allowed_type(p["type_id"])
        for f in p["connection_fields"]:
            if f["key"] == "template" and devtemplates.family(p["type_id"]) == "modbus":
                f["options"] = f["options"] + [devtemplates.PREFIX + n for n in own]
    return out


@app.get("/api/connections")
def connections():
    out = []
    for c in store.list_connections():
        c = _mask(c)
        c["variables"] = store.list_variables(c["id"])
        out.append(c)
    return out


@app.post("/api/connections")
def create_conn(c: ConnectionIn, request: Request):
    _sql_guard(request, c.type)
    _validate(c)
    if secretutil.masked_header_names((c.params or {}).get(secretutil.HEADERS_KEY)):
        raise HTTPException(400, "Zusätzliche Header: Werte bitte neu eingeben")
    try:
        cid = store.create_connection(c.model_dump())
    except Exception as e:
        raise HTTPException(400, str(e))
    if c.enabled:
        manager.start(cid)
    return {"id": cid}


@app.put("/api/connections/{cid}")
def update_conn(cid: int, c: ConnectionIn, request: Request):
    old = _conn_or_404(cid)
    _sql_guard(request, old["type"])
    _sql_guard(request, c.type)
    _validate(c)
    data = c.model_dump()
    if "write" not in c.model_fields_set:
        data.pop("write")
    data["params"] = _merge_secrets(data["params"], old["params"])
    try:
        store.update_connection(cid, data)
    except Exception as e:
        raise HTTPException(400, str(e))
    manager.start(cid) if c.enabled else manager.stop(cid)
    return {"ok": True}


@app.delete("/api/connections/{cid}")
def delete_conn(cid: int, request: Request):
    c = store.get_connection(cid)
    if c:
        _sql_guard(request, c["type"])
    manager.stop(cid)
    store.delete_connection(cid)
    return {"ok": True}


class ConnBulk(BaseModel):
    ids: list[int]
    action: str = "update"           # update | start | stop | delete
    set: dict[str, Any] = {}         # interval_s, targets, tags (+tags_merge), measurement, write_patch


@app.post("/api/connections/bulk-update")
def bulk_update_conns(b: ConnBulk, request: Request):
    known = {c["id"]: c for c in store.list_connections()}
    ids = [i for i in b.ids if i in known]
    for cid in ids:
        _sql_guard(request, known[cid]["type"])
    if b.action == "update":
        try:
            _check_write((b.set or {}).get("write_patch"), patch=True)
            if (b.set or {}).get("interval_s") not in (None, ""):
                b.set["interval_s"] = store.finite_num(b.set["interval_s"], "Abfrageintervall", 0, 10 ** 7)
        except ValueError as e:
            raise HTTPException(400, str(e))
    for cid in ids:
        c = known[cid]
        if b.action == "delete":
            manager.stop(cid)
            store.delete_connection(cid)
        elif b.action == "start":
            store.update_connection(cid, {"enabled": True})
            manager.start(cid)
        elif b.action == "stop":
            store.update_connection(cid, {"enabled": False})
            manager.stop(cid)
        else:
            s_, data = b.set, {}
            if s_.get("interval_s") not in (None, ""):
                data["interval_s"] = max(0.1, float(s_["interval_s"]))
            if "targets" in s_:
                data["targets"] = [int(x) for x in s_["targets"] or []]
            if "measurement" in s_:
                data["measurement"] = s_["measurement"] or ""
            if "tags" in s_:
                data["tags"] = {**(c.get("tags") or {}), **(s_["tags"] or {})} if s_.get("tags_merge") else (s_["tags"] or {})
            if s_.get("write_patch"):
                w = dict(c.get("write") or {})
                for k, x in s_["write_patch"].items():
                    if x is None:
                        w.pop(k, None)
                    else:
                        w[k] = x
                data["write"] = w
            if data:
                store.update_connection(cid, data)
                manager.restart_if_running(cid)
    return {"changed": len(ids)}


@app.post("/api/connections/{cid}/start")
def start_conn(cid: int):
    _conn_or_404(cid)
    store.update_connection(cid, {"enabled": True})
    manager.start(cid)
    return {"ok": True}


@app.post("/api/connections/{cid}/stop")
def stop_conn(cid: int):
    _conn_or_404(cid)
    store.update_connection(cid, {"enabled": False})
    manager.stop(cid)
    return {"ok": True}


def _plugin_of(c):
    """Plugin einer Verbindung; 409 statt 500, wenn der Typ nicht geladen ist (z. B. fehlende Bibliothek)."""
    p = REGISTRY.get(c["type"])
    if p is None:
        raise HTTPException(409, f"Verbindungstyp „{c['type']}“ ist nicht verfügbar (Plugin nicht geladen)")
    return p


@app.post("/api/connections/{cid}/reload-symbols")
def reload_symbols(cid: int):
    """Symboltabelle einer laufenden Verbindung neu laden (z. B. S7CommPlus nach einem Download in die SPS)."""
    c = _conn_or_404(cid)
    if not _plugin_of(c).supports_reload:
        raise HTTPException(400, "Dieser Verbindungstyp hat keine Symboltabelle")
    if not manager.reload_symbols(cid):
        raise HTTPException(409, "Verbindung ist nicht verbunden (beim Verbinden wird die Symboltabelle ohnehin neu geladen)")
    return {"ok": True}


@app.post("/api/connections/{cid}/test")
async def test_conn(cid: int):
    c = _conn_or_404(cid)
    try:
        return await run_in_threadpool(test_connection, c, store.list_variables(cid))
    except Exception as e:
        return JSONResponse({"ok": False, "error": f"{type(e).__name__}: {e}"}, status_code=200)


class DiagIn(BaseModel):
    type: str = ""
    params: dict[str, Any] | None = None


@app.post("/api/connections/{cid}/diagnose")
async def diagnose_conn(cid: int, request: Request, d: DiagIn | None = None):
    """Verbindungstest in Stufen (DNS, Ping, Port, Protokoll, Testwert). Optional mit ungespeicherten Parametern
    aus dem Formular; maskierte Passwörter kommen aus der gespeicherten Verbindung."""
    c = _conn_or_404(cid)
    if d is not None and d.params is not None:
        _sql_guard(request, c["type"])
        c = {**c, "params": _merge_secrets(_clean(d.params), c["params"])}
    return await run_in_threadpool(diag.run_test, c, store.list_variables(cid), cid in manager.workers)


@app.post("/api/connections/diagnose")
async def diagnose_new(d: DiagIn, request: Request):
    """Test einer noch nicht gespeicherten Verbindung (nur Netzwerk und Protokoll, ohne Variablen)."""
    if d.type not in REGISTRY:
        raise HTTPException(400, f"Unbekannter Verbindungstyp {d.type}")
    _sql_guard(request, d.type)
    if secretutil.has_masked(d.params):
        raise HTTPException(400, "Bitte Passwort/Token neu eingeben")
    return await run_in_threadpool(diag.run_test, {"type": d.type, "params": _clean(d.params or {})}, [])


@app.get("/api/diagnostics")
def diagnostics():
    """Daten der Diagnose-Seite: Verbindungen, Datenbanken (Schreibrate, Puffer), letzte Meldungen, System."""
    return {"system": diag.system_info(VERSION), "connections": manager.diagnostics(),
            "targets": targets.diagnostics(), "log": diag.LOG.items()[-100:]}


@app.post("/api/connections/{cid}/browse")
async def browse_conn(cid: int):
    c = _conn_or_404(cid)
    if not _plugin_of(c).supports_browse:
        raise HTTPException(400, "Dieser Verbindungstyp kann nicht durchsuchen")
    tname = str(c["params"].get("template") or "")
    if devtemplates.family(c["type"]) == "modbus" and tname.startswith(devtemplates.PREFIX):
        t = devtemplates.by_name(tname[len(devtemplates.PREFIX):])
        if not t:
            return {"ok": False, "error": f"Eigene Vorlage {tname[len(devtemplates.PREFIX):]} gibt es nicht mehr"}
        return {"ok": True, "items": devtemplates.items_for(t, c)}
    try:
        return {"ok": True, "items": await run_in_threadpool(browse_connection, c)}
    except Exception as e:
        return {"ok": False, "error": diag.redact(f"{type(e).__name__}: {e}")[:500]}


# ---------- Eigene Gerätevorlagen ----------
class TemplateFromConn(BaseModel):
    name: str = PField(..., max_length=devtemplates.NAME_MAX)
    description: str = PField("", max_length=devtemplates.DESC_MAX)
    ids: list[int] | None = None     # nur diese Variablen (leer = alle)


class TemplateMeta(BaseModel):
    name: str = PField(..., max_length=devtemplates.NAME_MAX)
    description: str = PField("", max_length=devtemplates.DESC_MAX)


def _tpl_or_404(tid: str) -> dict:
    t = devtemplates.get(tid)
    if not t:
        raise HTTPException(404, "Vorlage nicht gefunden")
    return t


def _tpl_file(t: dict) -> Response:
    name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in t["name"])[:60] or "vorlage"
    return Response(json.dumps(devtemplates.export(t), ensure_ascii=False, indent=1), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="vorlage_{name}.json"'})


@app.get("/api/device-templates")
def device_templates():
    from .plugins import _modbus_templates as mt
    return {"items": devtemplates.list_templates(), "builtin": list(mt.TEMPLATES)}


@app.post("/api/connections/{cid}/device-template")
def save_device_template(cid: int, b: TemplateFromConn):
    c = _conn_or_404(cid)
    vs = store.list_variables(cid)
    if b.ids:
        vs = [v for v in vs if v["id"] in set(b.ids)]
    if not vs:
        raise HTTPException(400, "Keine Variablen für die Vorlage")
    try:
        return devtemplates.add(devtemplates.from_connection(c, vs, b.name, b.description))
    except devtemplates.TemplateError as e:
        raise HTTPException(400, str(e))


@app.post("/api/device-templates/import")
async def import_device_template(request: Request):
    raw = await request.body()
    try:
        tpl, notes = devtemplates.parse(raw)
        return {**devtemplates.add(tpl), "notes": notes}
    except devtemplates.TemplateError as e:
        raise HTTPException(400, str(e))


@app.get("/api/device-templates/builtin/export")
def export_builtin_template(name: str):
    try:
        return _tpl_file(devtemplates.from_builtin(name))
    except KeyError:
        raise HTTPException(404, "Vorlage nicht gefunden")


@app.get("/api/device-templates/{tid}/export")
def export_device_template(tid: str):
    return _tpl_file(_tpl_or_404(tid))


@app.put("/api/device-templates/{tid}")
def update_device_template(tid: str, b: TemplateMeta):
    _tpl_or_404(tid)
    try:
        return devtemplates.update_meta(tid, b.name, b.description)
    except devtemplates.TemplateError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/device-templates/{tid}")
def delete_device_template(tid: str):
    _tpl_or_404(tid)
    devtemplates.delete(tid)
    return {"ok": True}


@app.get("/api/connections/{cid}/device-templates/{tid}/items")
def device_template_items(cid: int, tid: str):
    """Variablen einer eigenen Vorlage zum Auswählen, Adressen passend zur Verbindung."""
    c = _conn_or_404(cid)
    try:
        return {"ok": True, "items": devtemplates.items_for(_tpl_or_404(tid), c)}
    except devtemplates.TemplateError as e:
        raise HTTPException(400, str(e))


class AddrCheck(BaseModel):
    params: list[dict[str, Any]] = PField([], max_length=200)


@app.post("/api/connections/{cid}/check-addresses")
async def check_addresses(cid: int, b: AddrCheck, request: Request):
    """Adressen vor dem Speichern gegen das Gerät prüfen (bisher S7CommPlus). checked=false: Typ kann nicht prüfen
    oder Gerät nicht erreichbar – die Oberfläche speichert dann ohne Rückfrage."""
    c = _conn_or_404(cid)
    _sql_guard(request, c["type"])
    if not b.params:
        return {"checked": False, "errors": {}}
    if any(len(str(p.get("address") or "")) > 500 for p in b.params):
        raise HTTPException(400, "Adresse zu lang (max. 500 Zeichen)")
    try:
        r = await run_in_threadpool(check_variables, c, b.params)
    except Exception as e:  # noqa: BLE001
        return {"checked": False, "errors": {}, "error": diag.redact(f"{type(e).__name__}: {e}")[:300]}
    return {"checked": r is not None, "errors": {str(i): diag.redact(str(m))[:300] for i, m in (r or {}).items()}}


@app.post("/api/connections/{cid}/variables")
def create_var(cid: int, v: VariableIn, request: Request):
    ctype = _conn_or_404(cid)["type"]
    _sql_guard(request, ctype)
    try:
        _check_var(ctype, v.params, v.write)
        vid = store.create_variable(cid, _var_data(v))
    except Exception as e:
        raise HTTPException(400, str(e))
    manager.restart_if_running(cid)
    return {"id": vid}


@app.post("/api/connections/{cid}/variables/bulk")
def create_vars_bulk(cid: int, items: list[VariableIn], request: Request):
    ctype = _conn_or_404(cid)["type"]
    _sql_guard(request, ctype)
    created, skipped = 0, []
    for v in items:
        try:
            _check_var(ctype, v.params, v.write)
            store.create_variable(cid, _var_data(v))
            created += 1
        except Exception:
            skipped.append(v.name)
    manager.restart_if_running(cid)
    return {"created": created, "skipped": skipped}


@app.put("/api/variables/{vid}")
def update_var(vid: int, v: VariableIn, request: Request):
    old = store.get_variable(vid)
    if not old:
        raise HTTPException(404)
    ctype = _conn_or_404(old["connection_id"])["type"]
    _sql_guard(request, ctype)
    try:
        _check_var(ctype, v.params, v.write)
        data = _var_data(v, update=True)
        if "unit" in data and "meter" not in data and (old.get("meter") or {}).get("kind"):
            data["meter"] = {**old["meter"], "unit": data["unit"]}   # Zähler-Einheit mitziehen
        store.update_variable(vid, data)
    except Exception as e:
        raise HTTPException(400, str(e))
    manager.restart_if_running(old["connection_id"])
    return {"ok": True}


@app.post("/api/variables/{vid}/meter-reset")
def meter_reset(vid: int, request: Request):
    """Bereinigung des Zählers neu beginnen: nächster Wert gilt wieder 1:1 (z. B. nach falscher Erkennung)."""
    v = store.get_variable(vid)
    if not v:
        raise HTTPException(404)
    _sql_guard(request, _conn_or_404(v["connection_id"])["type"])
    manager.stop(v["connection_id"]) if v["connection_id"] in manager.workers else None
    was = v["connection_id"]
    meter_mod.reset(vid)
    if store.get_connection(was) and store.get_connection(was).get("enabled"):
        manager.start(was)
    return {"ok": True}


# ---------- Massenänderungen / CSV ----------
class BulkUpdate(BaseModel):
    ids: list[int]
    set: dict[str, Any] = {}      # enabled, scale, offset, measurement, tags, write, params (teilweise), interval_s
    delete: bool = False


@app.post("/api/connections/{cid}/variables/bulk-update")
def bulk_update_vars(cid: int, b: BulkUpdate, request: Request):
    c_type = _conn_or_404(cid)["type"]
    _sql_guard(request, c_type)
    own = {v["id"]: v for v in store.list_variables(cid)}
    ids = [i for i in b.ids if i in own]
    try:
        unit_set = units.clean(b.set["unit"]) if "unit" in b.set and not b.delete else ""
    except ValueError as e:
        raise HTTPException(400, str(e))
    iv_set = None
    if "interval_s" in b.set and not b.delete and b.set["interval_s"] not in (None, ""):
        try:
            iv_set = float(b.set["interval_s"])
        except (TypeError, ValueError):
            raise HTTPException(400, "Abfrageintervall: Zahl erwartet")
        if not 0 <= iv_set <= store.MAX_INTERVAL_S:
            raise HTTPException(400, "Abfrageintervall: 0 (wie Verbindung) bis 604800 s")
    bulk_vals = {}
    try:
        if not b.delete:
            _check_write(b.set.get("write"))
            _check_write(b.set.get("write_patch"), patch=True)
            for k in ("scale", "offset"):
                if k in b.set:
                    bulk_vals[k] = store.finite_num(b.set[k], {"scale": "Faktor", "offset": "Offset"}[k])
            if "enabled" in b.set:
                bulk_vals["enabled"] = bool(b.set["enabled"])
            if "measurement" in b.set:
                m = b.set["measurement"]
                if m is not None and not isinstance(m, str):
                    raise ValueError("Measurement: Text erwartet")
                bulk_vals["measurement"] = (m or "")[:200]
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not b.delete and b.set.get("params"):  # erst alle prüfen, damit nicht nur ein Teil geändert wird
        for vid in ids:
            try:
                _check_var(c_type, {**(own[vid].get("params") or {}), **b.set["params"]})
            except ValueError as e:
                raise HTTPException(400, f"{own[vid]['name']}: {e}")
    for vid in ids:
        if b.delete:
            store.delete_variable(vid)
            continue
        v, s_ = own[vid], b.set
        data = {}
        for k in ("enabled", "scale", "offset", "measurement"):
            if k in s_:
                data[k] = bulk_vals[k]
        if "unit" in s_:
            data["unit"] = unit_set
            if (v.get("meter") or {}).get("kind"):
                data["meter"] = {**v["meter"], "unit": unit_set}
        if "tags" in s_:
            data["tags"] = {**(v.get("tags") or {}), **(s_["tags"] or {})} if s_.get("tags_merge") else (s_["tags"] or {})
        if iv_set is not None:
            data["interval_s"] = iv_set
        if "write" in s_:
            data["write"] = s_["write"] or {}
        if s_.get("write_patch"):  # einzelne Schreib-Einstellungen ändern, Rest behalten (None = entfernen)
            w = dict(v.get("write") or {})
            for k, x in s_["write_patch"].items():
                if x is None:
                    w.pop(k, None)
                else:
                    w[k] = x
            data["write"] = w
        if s_.get("params"):
            data["params"] = {**(v.get("params") or {}), **s_["params"]}
        if data:
            store.update_variable(vid, data)
    manager.restart_if_running(cid)
    return {"changed": len(ids)}


CSV_BASE = ["name", "enabled", "scale", "offset", "measurement", "tags", "schreiben", "totzone", "spaetestens_s", "einheit",
            "intervall_s", "bedingung"]


@app.post("/api/connections/{cid}/ets-import")
async def ets_import(cid: int, request: Request, filename: str = ""):
    """ETS-Projekt (.knxproj) oder Gruppenadressen-Export (XML/CSV) lesen -> Auswahlliste (es wird nichts gespeichert)."""
    from .plugins import _ets
    from .plugins.knx import ets_items
    c = _conn_or_404(cid)
    if c["type"] != "knx":
        raise HTTPException(400, "ETS-Import nur bei KNX-Verbindungen")
    if int(request.headers.get("content-length") or 0) > _ets.MAX_UPLOAD:
        raise HTTPException(413, "Datei zu groß (max. 60 MB)")
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > _ets.MAX_UPLOAD:
            raise HTTPException(413, "Datei zu groß (max. 60 MB)")
    pw = request.headers.get("x-ets-password", "")
    try:
        entries = await run_in_threadpool(_ets.parse, bytes(raw), filename[:200], pw)
    except _ets.PasswordNeeded as e:
        return {"ok": False, "password_needed": True, "error": str(e)}
    except _ets.EtsError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:
        log.warning("ETS-Import fehlgeschlagen: %s", e)
        return {"ok": False, "error": "Datei konnte nicht gelesen werden"}
    if not entries:
        return {"ok": False, "error": "Keine Gruppenadressen in der Datei gefunden"}
    return {"ok": True, "items": units.fill(ets_items(entries))}


@app.get("/api/connections/{cid}/variables.csv")
def export_vars_csv(cid: int):
    c = _conn_or_404(cid)
    keys = [f.key for f in REGISTRY[c["type"]].variable_fields] if c["type"] in REGISTRY else []
    for v in store.list_variables(cid):  # Parameter, die das Plugin (nicht mehr) kennt, trotzdem mitnehmen
        keys += [k for k in v["params"] if k not in keys]
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(CSV_BASE + keys)
    for v in store.list_variables(cid):
        wr = v.get("write") or {}
        w.writerow([v["name"], 1 if v["enabled"] else 0, str(v["scale"]).replace(".", ","), str(v["offset"]).replace(".", ","),
                    v["measurement"], ",".join(f"{k}={x}" for k, x in (v.get("tags") or {}).items()),
                    {"immer": "immer", "aenderung": "aenderung"}.get(wr.get("mode"), ""),
                    str(wr.get("deadband", "")).replace(".", ","), wr.get("heartbeat_s", ""), _unit_of(v),
                    str(v.get("interval_s") or "").replace(".", ","), wr.get("condition", "")]
                   + [v["params"].get(k, "") for k in keys])
    name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in c["name"])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="variablen_{name}.csv"'})


def _num(x, default=None):
    x = str(x if x is not None else "").strip().replace(",", ".")
    if x == "":
        return default
    return float(x)


@app.post("/api/connections/{cid}/variables.csv")
async def import_vars_csv(cid: int, request: Request):
    c = _conn_or_404(cid)
    _sql_guard(request, c["type"])
    raw = await request.body()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(413, "CSV-Datei zu groß (max. 5 MB)")
    text = raw.decode("utf-8-sig", "replace")
    if not text.strip():
        raise HTTPException(400, "Leere Datei")
    dialect = ";" if text.split("\n", 1)[0].count(";") >= text.split("\n", 1)[0].count(",") else ","
    rows = list(csv.DictReader(io.StringIO(text), delimiter=dialect))
    if not rows or "name" not in rows[0]:
        raise HTTPException(400, "Spalte 'name' fehlt (erste Zeile = Spaltennamen, Trennzeichen ; oder ,)")
    fields = {f.key: f for f in REGISTRY[c["type"]].variable_fields} if c["type"] in REGISTRY else {}
    existing = {v["name"]: v for v in store.list_variables(cid)}
    created = updated = 0
    errors = []
    for n, r in enumerate(rows, start=2):
        name = (r.get("name") or "").strip()
        if not name:
            continue
        try:
            params = {}
            for k, val in r.items():
                if k in CSV_BASE or k is None:
                    continue
                val = (val or "").strip()
                if val == "":
                    continue
                f = fields.get(k)
                params[k] = _num(val) if f is not None and f.type == "number" else val
                if isinstance(params[k], float) and params[k].is_integer():
                    params[k] = int(params[k])
            tags = {}
            for part in (r.get("tags") or "").split(","):
                if "=" in part:
                    a, b_ = part.split("=", 1)
                    tags[a.strip()] = b_.strip()
            wr = {}
            mode = (r.get("schreiben") or "").strip().lower()
            if mode in ("immer", "aenderung", "änderung"):
                wr["mode"] = "aenderung" if mode != "immer" else "immer"
            if _num(r.get("totzone")) is not None:
                wr["deadband"] = _num(r.get("totzone"))
            if _num(r.get("spaetestens_s")) is not None:
                wr["heartbeat_s"] = _num(r.get("spaetestens_s"))
            if "bedingung" in r:   # ältere CSV-Dateien ohne Spalte: Bedingung nicht anfassen
                if (r.get("bedingung") or "").strip():
                    wr["condition"] = r["bedingung"].strip()
            elif ((existing.get(name) or {}).get("write") or {}).get("condition"):
                wr["condition"] = existing[name]["write"]["condition"]
            _check_write(wr)
            missing = [f.label for f in fields.values() if f.required and f.key not in params]
            if missing:
                raise ValueError("fehlt: " + ", ".join(missing))
            if c["type"] in REGISTRY:
                REGISTRY[c["type"]].validate_variable(params)
            data = {"name": name, "enabled": str(r.get("enabled", "1")).strip().lower() not in ("0", "nein", "false", "no"),
                    "scale": _num(r.get("scale"), 1.0), "offset": _num(r.get("offset"), 0.0),
                    "measurement": (r.get("measurement") or "").strip(), "tags": tags, "params": params, "write": wr}
            if "einheit" in r:   # ältere CSV-Dateien ohne Spalte: Einheit nicht anfassen
                data["unit"] = units.clean(r.get("einheit"))
                old_m = (existing.get(name) or {}).get("meter") or {}
                if old_m.get("kind"):
                    data["meter"] = {**old_m, "unit": data["unit"]}
            if "intervall_s" in r:   # ältere CSV-Dateien ohne Spalte: Intervall nicht anfassen
                iv = _num(r.get("intervall_s"), 0.0)
                if not 0 <= iv <= store.MAX_INTERVAL_S:
                    raise ValueError("intervall_s: 0 (wie Verbindung) bis 604800 s")
                data["interval_s"] = iv
            if name in existing:
                store.update_variable(existing[name]["id"], data)
                updated += 1
            else:
                store.create_variable(cid, data)
                created += 1
        except Exception as e:
            errors.append(f"Zeile {n} ({name}): {e}")
    manager.restart_if_running(cid)
    return {"created": created, "updated": updated, "errors": errors[:50]}


@app.delete("/api/variables/{vid}")
def delete_var(vid: int, request: Request):
    old = store.get_variable(vid)
    if old:
        _sql_guard(request, _conn_or_404(old["connection_id"])["type"])
        store.delete_variable(vid)
        manager.restart_if_running(old["connection_id"])
    return {"ok": True}


@app.get("/api/status")
def status():
    return {"version": VERSION, "targets": targets.status(), "connections": manager.status()}


# ---------- Schreibziele ----------
@app.get("/api/target-types")
def target_types():
    return [c.describe() for c in TARGET_TYPES.values()]


@app.get("/api/targets")
def list_targets():
    return [_mask_target(t) for t in store.list_targets()]


def _check_target(t: TargetIn, tid: int | None = None):
    if t.type not in TARGET_TYPES:
        raise HTTPException(400, f"Unbekannter Zieltyp {t.type}")
    for f in TARGET_TYPES[t.type].fields:
        if f.required and not str(t.params.get(f.key, "")).strip():
            raise HTTPException(400, f"Feld '{f.label}' fehlt")
    check = getattr(TARGET_TYPES[t.type], "validate", None)
    if check:
        try:
            check(t.params)
        except ValueError as e:
            raise HTTPException(400, str(e))
    if t.type == internal_db.TYPE_ID and (other := internal_db.file_owner(t.params, tid)):
        raise HTTPException(400, f"Diese Datei verwendet schon die Datenbank „{other['name']}“ – bitte einen anderen "
                                 f"Dateinamen wählen")
    try:
        retention.cfg(t.params)
    except retention.RetentionError as e:
        raise HTTPException(400, str(e))


def _clean(params):
    return {k: (v.strip() if isinstance(v, str) and k not in ("password",) else v) for k, v in params.items()}


@app.post("/api/targets")
def create_target(t: TargetIn):
    _check_target(t)
    data = t.model_dump()
    data["params"] = _clean(data["params"])
    try:
        tid = store.create_target(data)
    except Exception as e:
        raise HTTPException(400, str(e))
    targets.reload()
    return {"id": tid}


@app.put("/api/targets/{tid}")
def update_target(tid: int, t: TargetIn):
    old = store.get_target(tid)
    if not old:
        raise HTTPException(404)
    _check_target(t, tid)
    data = t.model_dump()
    data["params"] = _merge_secrets(_clean(data["params"]), old["params"])
    try:
        store.update_target(tid, data)
    except Exception as e:
        raise HTTPException(400, str(e))
    targets.reload()
    usage.refresh(tid)
    return {"ok": True}


@app.delete("/api/targets/{tid}")
def delete_target(tid: int):
    store.delete_target(tid)
    retention.forget(tid)
    usage.forget(tid)
    targets.reload()
    return {"ok": True}


@app.post("/api/targets/test")
async def test_target(t: TargetIn, id: int | None = None):
    """Testet die übergebenen (evtl. ungespeicherten) Werte; maskierte Passwörter kommen aus dem gespeicherten Ziel."""
    if t.type not in TARGET_TYPES:
        return {"ok": False, "error": "Unbekannter Zieltyp"}
    params = _clean(t.params)
    if id:
        old = store.get_target(id)
        if old:
            params = _merge_secrets(params, old["params"])
    tgt = TARGET_TYPES[t.type](params)
    try:
        return {"ok": True, **(await run_in_threadpool(tgt.test))}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}"[:600]}
    finally:
        tgt.close()


# ---------- Aufbewahrung/Verdichtung ----------
def _target_or_404(tid):
    t = store.get_target(tid)
    if not t:
        raise HTTPException(404)
    return t


@app.get("/api/targets/{tid}/retention")
def retention_info(tid: int):
    return retention.info(_target_or_404(tid))


@app.post("/api/targets/{tid}/retention/preview")
async def retention_preview(tid: int):
    t = _target_or_404(tid)
    try:
        return await run_in_threadpool(retention.preview, t)
    except retention.RetentionError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, diag.redact(f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}")[:400])


class RetentionConfirm(BaseModel):
    fingerprint: str


@app.post("/api/targets/{tid}/retention/confirm")
def retention_confirm(tid: int, b: RetentionConfirm):
    try:
        retention.confirm(_target_or_404(tid), b.fingerprint)
    except retention.RetentionError as e:
        raise HTTPException(400, str(e))
    return retention.info(store.get_target(tid))


@app.post("/api/targets/{tid}/retention/run")
def retention_run(tid: int):
    t = _target_or_404(tid)
    if not retention.confirmed(t):
        raise HTTPException(400, "Aufbewahrung ist nicht bestätigt")
    retention.wake(tid)
    return {"ok": True}


# ---------- Verlauf (Datenbank-Viewer) ----------
@app.get("/api/history/series")
def history_series():
    """Auswählbare Variablen je Verbindung (aus der Konfiguration)."""
    out = []
    for c in store.list_connections():
        out.append({"connection": c["name"], "measurement": c.get("measurement") or c["name"],
                    "targets": c.get("targets") or [],
                    "variables": [{"name": v["name"], "measurement": v.get("measurement") or c.get("measurement") or c["name"],
                                   "unit": _unit_of(v),
                                   **({"meter": {"kind": v["meter"].get("kind"), "unit": _unit_of(v),
                                                 "stichtag": v["meter"].get("stichtag")}}
                                      if meter_mod.active(v.get("meter")) else {})}
                                  for v in store.list_variables(c["id"])]})
    return {"connections": out,
            "targets": [{"id": t["id"], "name": t["name"], "type": t["type"]} for t in store.list_targets()
                        if TARGET_TYPES.get(t["type"]) and TARGET_TYPES[t["type"]].supports_history]}


class HistoryQuery(BaseModel):
    target: int
    connection: str
    measurement: str
    fields: list[str] = PField(max_length=50)
    start: float = PField(allow_inf_nan=False)  # Unix-Sekunden
    end: float = PField(allow_inf_nan=False)
    points: int = PField(800, ge=50, le=5000)


def _unit_of(v) -> str:
    """Einheit der Variable; Variablen von vor v0.24 hatten sie nur beim Zähler."""
    v = v or {}
    return v.get("unit") or ((v.get("meter") or {}).get("unit") if (v.get("meter") or {}).get("kind") else "") or ""


def _var_cfg(connection, field):
    c = next((x for x in store.list_connections() if x["name"] == connection), None)
    return next((x for x in store.list_variables(c["id"]) if x["name"] == field), None) if c else None


def _meter_cfg(connection, field):
    return (_var_cfg(connection, field) or {}).get("meter") or {}


MAX_RANGE_S = 20 * 366 * 86400
MAX_TS = 253_000_000_000    # ~ Jahr 9990, darüber scheitert datetime


def _check_range(start, end):
    """Zeitbereich einer Abfrage: endlich, ab 1970, start < end, höchstens 20 Jahre (sonst 400 statt 500)."""
    try:
        start, end = float(start), float(end)
    except (TypeError, ValueError):
        raise HTTPException(400, "Zeitbereich: Zahl erwartet") from None
    if not (math.isfinite(start) and math.isfinite(end)) or start < 0 or end > MAX_TS:
        raise HTTPException(400, "Zeitbereich ungültig")
    if start >= end:
        raise HTTPException(400, "Zeitbereich: Beginn muss vor dem Ende liegen")
    if end - start > MAX_RANGE_S:
        raise HTTPException(400, "Zeitbereich zu groß (höchstens 20 Jahre)")


async def _consumption(target_id, connection, measurement, fields, start, end, period):
    """Verbrauch je Zeitraum aus dem (bereinigten) Zählerstand: {feld: [[von, bis, verbrauch, stand_von, stand_bis]]}"""
    _check_range(start, end)
    t = store.get_target(target_id)
    if not t:
        raise HTTPException(404, "Datenbank nicht gefunden")
    if period not in meter_mod.PERIODS:
        raise HTTPException(400, "Unbekannter Zeitraum")
    cfgs = {f: _meter_cfg(connection, f) for f in fields}
    try:
        bnds = {f: meter_mod.bounds(start, end, period, cfgs[f]) for f in fields}
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if any(len(b) > 2000 for b in bnds.values()):
        raise HTTPException(400, "Zu viele Balken – größeren Zeitraum je Balken wählen")
    q0 = min(b[0] for b in bnds.values()) - (7 * 86400 if period != "stunde" else 86400)   # Stand davor
    q1 = max(b[-1] for b in bnds.values())
    bucket = meter_mod.bucket_for(period, q0, q1)
    tgt = TARGET_TYPES[t["type"]](t["params"])
    try:
        data = await _db_run(tgt, tgt.history, measurement, connection, fields, q0, min(q1, time.time() + 60), bucket, "max")
    except Exception as e:
        raise _db_http(e) from None
    finally:
        tgt.close()
    return {f: meter_mod.consumption(data.get(f, []), bnds[f]) for f in fields}


class ConsumptionQuery(BaseModel):
    target: int
    connection: str
    measurement: str
    fields: list[str] = PField(max_length=8)
    start: float = PField(allow_inf_nan=False)
    end: float = PField(allow_inf_nan=False)
    period: str = "tag"


@app.post("/api/history/consumption")
async def history_consumption(q: ConsumptionQuery):
    return {"bars": await _consumption(q.target, q.connection, q.measurement, q.fields, q.start, q.end, q.period)}


# ---------- Grenzen für Datenbank-Leseabfragen (Verlauf, Verbrauch, Übersicht, MCP, Dashboards) ----------
# Jede Abfrage belegt einen Thread des Threadpools. Ohne Grenze konnte ein Token mit vielen parallelen Abfragen
# gegen eine hängende Datenbank alle Threads belegen und Oberfläche/API für alle blockieren.
DB_MAX_TOTAL = 8        # gleichzeitige Datenbank-Abfragen insgesamt
DB_MAX_USER = 3         # je Benutzer/Token
DB_WAIT_S = 20          # so lange auf einen freien Platz warten, dann 429
DB_CALL_BUDGET_S = 60   # Gesamtfrist je Aufruf (alle Einzelabfragen zusammen)
_db_req: contextvars.ContextVar = contextvars.ContextVar("dc_db_req", default=None)   # (Schlüssel, Frist)
_db_busy: dict = {"_total": 0}


def _db_request_ctx(user: dict | None):
    """Je Anfrage (Middleware): wer fragt, und bis wann alle Datenbank-Abfragen dieses Aufrufs fertig sein müssen."""
    key = None
    if user:
        key = f"{user.get('username', '?')}:{(user.get('_token') or {}).get('id', '')}"
    _db_req.set((key, time.monotonic() + DB_CALL_BUDGET_S))


async def _db_run(tgt, fn, *args):
    """fn(*args) im Threadpool, begrenzt (insgesamt/je Benutzer) und mit Gesamtfrist des Aufrufs."""
    ctx = _db_req.get()
    key, deadline = ctx if ctx else (None, None)
    if deadline is not None and time.monotonic() > deadline:
        raise TimeoutError("Gesamtfrist der Abfrage überschritten")
    give_up = time.monotonic() + DB_WAIT_S
    while _db_busy["_total"] >= DB_MAX_TOTAL or (key is not None and _db_busy.get(key, 0) >= DB_MAX_USER):
        if time.monotonic() > give_up:
            raise HTTPException(429, "Zu viele gleichzeitige Datenbank-Abfragen – bitte gleich noch einmal",
                                headers={"Retry-After": "10"})
        await asyncio.sleep(0.05)
    _db_busy["_total"] += 1
    if key is not None:
        _db_busy[key] = _db_busy.get(key, 0) + 1
    tgt.deadline = deadline
    try:
        return await run_in_threadpool(fn, *args)
    finally:
        _db_busy["_total"] -= 1
        if key is not None:
            _db_busy[key] -= 1
            if _db_busy[key] <= 0:
                _db_busy.pop(key, None)


def _db_http(e: Exception) -> HTTPException:
    if isinstance(e, HTTPException):
        return e
    if isinstance(e, TimeoutError):
        return HTTPException(504, "Abfrage dauert zu lange (Gesamtfrist 60 s) – Zeitraum oder Variablen eingrenzen")
    return HTTPException(400, _db_err(e))


def _db_err(e: Exception) -> str:
    """Fehlermeldung einer Datenbankabfrage: erste Zeile, Zugangsdaten maskiert."""
    return f"{type(e).__name__}: {diag.redact(str(e).splitlines()[0] if str(e) else '')}"[:500]


async def _history(target_id, connection, measurement, fields, start, end, points, agg="mean"):
    t = store.get_target(target_id)
    if not t:
        raise HTTPException(404, "Datenbank nicht gefunden")
    _check_range(start, end)
    if not fields:
        return {}, 1
    span = max(1.0, end - start)
    bucket = max(1, int(span / points))
    tgt = TARGET_TYPES[t["type"]](t["params"])
    try:
        data = await _db_run(tgt, tgt.history, measurement, connection, fields, start, end, bucket, agg)
    except Exception as e:
        raise _db_http(e) from None
    finally:
        tgt.close()
    return data, bucket


async def _extremes(target_id, connection, measurement, fields, start, end):
    """Exakte Kennwerte je Variable über den Zeitraum (Übersicht /api/v1/summary, MCP get_summary)."""
    t = store.get_target(target_id)
    if not t:
        raise HTTPException(404, "Datenbank nicht gefunden")
    _check_range(start, end)
    if not fields:
        return {}
    tgt = TARGET_TYPES[t["type"]](t["params"])
    try:
        return await _db_run(tgt, tgt.extremes, measurement, connection, fields, start, end)
    except Exception as e:
        raise _db_http(e) from None
    finally:
        tgt.close()


async def _stored_fields(target_id, connection, measurements, start, end):
    """Felder, die zu einer Verbindung in der Datenbank liegen (auch gelöschte/umbenannte Variablen)."""
    t = store.get_target(target_id)
    if not t:
        raise HTTPException(404, "Datenbank nicht gefunden")
    _check_range(start, end)
    tgt = TARGET_TYPES[t["type"]](t["params"])
    try:
        return await _db_run(tgt, tgt.stored_fields, measurements, connection, start, end)
    except Exception as e:
        raise _db_http(e) from None
    finally:
        tgt.close()


@app.post("/api/history")
async def history(q: HistoryQuery):
    data, bucket = await _history(q.target, q.connection, q.measurement, q.fields, q.start, q.end, q.points)
    return {"series": data, "bucket_s": bucket}


# ---------- Voreingestellte Ansichten ----------
class ViewItem(BaseModel):
    c: str          # Verbindung
    m: str          # Measurement
    f: str          # Variable (Feld)


class ViewIn(BaseModel):
    name: str
    target: int
    items: list[ViewItem] = PField(min_length=1, max_length=8)
    range_s: int = PField(86400, ge=60, le=10 * 366 * 86400)
    split: bool = True
    shared: bool = True
    period: str = PField("", pattern=r"^(|stunde|tag|woche|monat|jahr)$")   # leer = Verlauf, sonst Verbrauch je Zeitraum


@app.get("/api/views")
def views_list(request: Request):
    tn = {t["id"]: t["name"] for t in store.list_targets()}
    return [{**v, "target_name": tn.get(v["target"], "?")} for v in auth.views_for(_user(request))]


def _check_view(v: ViewIn, vid=None):
    if not v.name.strip():
        raise HTTPException(400, "Name eingeben")
    if not store.get_target(v.target):
        raise HTTPException(400, "Datenbank nicht gefunden")
    for x in auth.list_views():
        if x["name"].lower() == v.name.strip().lower() and x["id"] != vid:
            raise HTTPException(400, "Eine Ansicht mit diesem Namen gibt es schon")


@app.post("/api/views")
def views_create(v: ViewIn):
    _check_view(v)
    return {"id": auth.save_view(v.model_dump())}


@app.put("/api/views/{vid}")
def views_update(vid: int, v: ViewIn):
    if not auth.get_view(vid):
        raise HTTPException(404, "Ansicht nicht gefunden")
    _check_view(v, vid)
    auth.save_view(v.model_dump(), vid)
    return {"ok": True}


@app.delete("/api/views/{vid}")
def views_delete(vid: int):
    auth.delete_view(vid)
    for u in auth.list_users():
        if vid in u["views"]:
            auth.update_user(u["id"], {"views": [x for x in u["views"] if x != vid]})
    return {"ok": True}


def _meter_pub(connection, field):
    v = _var_cfg(connection, field) or {}
    m = v.get("meter") or {}
    return {"kind": m.get("kind"), "unit": _unit_of(v)} if meter_mod.active(m) else {}


class ViewRange(BaseModel):
    start: float = PField(allow_inf_nan=False)
    end: float = PField(allow_inf_nan=False)
    points: int = PField(800, ge=50, le=5000)


@app.post("/api/views/{vid}/history")
async def views_history(vid: int, r: ViewRange, request: Request):
    v = next((x for x in auth.views_for(_user(request)) if x["id"] == vid), None)
    if not v:
        raise HTTPException(404, "Ansicht nicht gefunden oder nicht freigegeben")
    groups = {}
    for i, it in enumerate(v["items"]):
        groups.setdefault((it["c"], it["m"]), []).append((i, it["f"]))
    if v.get("period"):
        bars = {}
        for (c, m), lst in groups.items():
            data = await _consumption(v["target"], c, m, [f for _, f in lst], r.start, r.end, v["period"])
            for i, f in lst:
                bars[str(i)] = data.get(f, [])
        return {"bars": bars, "meters": {str(i): _meter_pub(it["c"], it["f"]) for i, it in enumerate(v["items"])}}
    out, bucket = {}, 1
    for (c, m), lst in groups.items():
        data, bucket = await _history(v["target"], c, m, [f for _, f in lst], r.start, r.end, r.points)
        for i, f in lst:
            out[str(i)] = data.get(f, [])
    return {"series": out, "bucket_s": bucket,
            "units": {str(i): _unit_of(_var_cfg(it["c"], it["f"])) for i, it in enumerate(v["items"])}}


# ---------- Dashboards (Kacheln) ----------
class DashboardIn(BaseModel):
    id: str = PField("", max_length=20)
    name: str = PField(max_length=100)
    shared: bool = True
    target: int | None = None
    tiles: list[dict[str, Any]] = PField([], max_length=dash_mod.MAX_TILES)


def _history_target_ids():
    return {t["id"] for t in store.list_targets() if TARGET_TYPES.get(t["type"]) and TARGET_TYPES[t["type"]].supports_history}


def _dash_or_404(did: str, request: Request):
    d = next((x for x in dash_mod.visible(dash_mod.load(), _user(request)["role"]) if x["id"] == did), None)
    if not d:
        raise HTTPException(404, "Dashboard nicht gefunden oder nicht freigegeben")
    return d


@app.get("/api/dashboards")
def dashboards_list(request: Request):
    role = _user(request)["role"]
    edit = role in ("admin", "bearbeiter")
    items = dash_mod.visible(dash_mod.load(), role)
    out = {"items": items, "can_edit": edit,
           "max_tiles": dash_mod.MAX_TILES, "ranges": list(dash_mod.RANGES),
           "images": dash_images.metas(dash_mod.images_used(items))}
    if edit:
        out["targets"] = [{"id": t["id"], "name": t["name"]} for t in store.list_targets() if t["id"] in _history_target_ids()]
    return out


def _dash_save(data: dict) -> dict:
    """Dashboard prüfen und speichern (Oberfläche und MCP). ValueError bei Fehlern."""
    known = set(dash_mod.var_index())
    old = {x["id"]: x for x in dash_mod.load()}.get(data.get("id"))
    # Kacheln, deren Variable inzwischen gelöscht/umbenannt wurde, dürfen beim Umsortieren bleiben
    keep = {cf for t in (old or {}).get("tiles", []) for cf in dash_mod.tile_vars(t)}
    clean = dash_mod.clean(data, _history_target_ids() | ({old["target"]} if old and old.get("target") else set()),
                           known | keep)
    old_imgs = {t.get("img") for t in (old or {}).get("tiles", [])}
    for t in clean["tiles"]:
        if t.get("img") and t["img"] not in old_imgs and dash_images.get(t["img"]) is None:
            raise ValueError("Anlagenbild nicht gefunden – bitte erneut hochladen")
    saved = dash_mod.upsert(clean)
    dash_images.gc(dash_mod.images_used())
    return saved


@app.post("/api/dashboards")
def dashboards_save(d: DashboardIn):
    try:
        return _dash_save(d.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/dashboards/{did}")
def dashboards_delete(did: str):
    if not dash_mod.delete(did):
        raise HTTPException(404, "Dashboard nicht gefunden")
    dash_images.gc(dash_mod.images_used())
    return {"ok": True}


@app.post("/api/dashboards/images")
async def dashboards_image_upload(request: Request, filename: str = ""):
    """Bild für die Kachel „Anlagenbild“ (Rohdaten im Body). Prüft Typ, Größe und bei SVG den Inhalt."""
    if int(request.headers.get("content-length") or 0) > dash_images.MAX_BYTES:
        raise HTTPException(413, "Bild zu groß (höchstens 2 MB)")
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > dash_images.MAX_BYTES:
            raise HTTPException(413, "Bild zu groß (höchstens 2 MB)")

    def save():
        dash_images.gc(dash_mod.images_used())   # Platz schaffen, bevor die Höchstzahl greift
        return dash_images.save(bytes(raw), filename[:100])
    try:
        return await run_in_threadpool(save)
    except dash_images.ImageError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/dashboards/images/{iid}")
def dashboards_image(iid: str, request: Request):
    """Bild ausliefern; Betrachter nur, wenn es in einem für sie sichtbaren Dashboard steckt."""
    role = _user(request)["role"]
    if role not in ("admin", "bearbeiter") and iid not in dash_mod.images_used(dash_mod.visible(dash_mod.load(), role)):
        raise HTTPException(404, "Bild nicht gefunden")
    d = dash_images.get(iid)
    if not d:
        raise HTTPException(404, "Bild nicht gefunden")
    return Response(base64.b64decode(d["data"]), media_type=d["mime"], headers=dash_images.HEADERS)


@app.get("/api/dashboards/{did}/live")
def dashboards_live(did: str, request: Request):
    d = _dash_or_404(did, request)
    tiles = dash_mod.live(d, manager.status(), _unit_of, time.time())
    al = [t for t in d.get("tiles", []) if t.get("kind") == "alarms"]
    if al:
        feed = _alarm_feed()
        if _user(request)["role"] not in ("admin", "bearbeiter"):   # Fehlertexte (Adressen) nur für Admin/Bearbeiter
            feed = [{**a, "detail": None} if a["kind"] == "fault" else a for a in feed]
        used = {cf for t in d.get("tiles", []) for cf in dash_mod.tile_vars(t)}
        cnames = {c for c, _ in used}
        fkeys = {f"fault:c{c['id']}" for c in store.list_connections() if c["name"] in cnames}
        for t in al:
            lst = feed if t.get("scope") == "all" else [
                a for a in feed if (a["connection"], a["variable"]) in used or a["key"] in fkeys]
            tiles[t["id"]] = {"state": "ok", "alarms": sorted(lst, key=lambda a: -(a.get("since") or 0))[:50]}
    return {"tiles": tiles, "now": time.time()}


@app.post("/api/dashboards/{did}/spark")
async def dashboards_spark(did: str, request: Request):
    """Alles, was die Kacheln aus der Datenbank brauchen: Verlaufslinien/Kurven ("series") und Balken, Heatmap,
    Zeitleiste ("extra"). Die Abfragen laufen nacheinander (belegt also höchstens einen Platz der Grenze für
    gleichzeitige Abfragen), Balken/Heatmap/Zeitleiste kommen aus dem Zwischenspeicher, solange er gilt."""
    d = _dash_or_404(did, request)
    if not d.get("target") or not store.get_target(d["target"]):
        return {"series": {}, "info": "Keine Datenbank für Verlaufslinien gewählt"}
    out, errs, extra = {}, [], {}
    now = time.time()
    for (rng, c, m, pts), lst in (await run_in_threadpool(dash_mod.spark_groups, d)).items():
        try:
            data, _ = await _history(d["target"], c, m, sorted({f for _, f in lst}), now - rng, now, pts)
        except HTTPException as e:
            errs.append(str(e.detail))
            continue
        for key, f in lst:
            out[key] = data.get(f, [])
    idx = await run_in_threadpool(dash_mod.var_index)
    for t in d.get("tiles", []):
        if t["kind"] not in ("bars", "heatmap", "timeline"):
            continue
        try:
            extra[t["id"]] = await _dash_extra(d["target"], t, idx, now)
        except HTTPException as e:
            extra[t["id"]] = {"error": str(e.detail)}
            errs.append(str(e.detail))
    return {"series": out, "extra": extra, **({"error": errs[0]} if errs else {})}


async def _dash_extra(target: int, t: dict, idx: dict, now: float) -> dict:
    """Daten einer Balken-, Heatmap- oder Zeitleisten-Kachel (mit Zwischenspeicher)."""
    refs = [dash_mod.var_ref(x["c"], x["f"], idx) for x in t["items"]] if t["kind"] == "timeline" \
        else [dash_mod.var_ref(t["c"], t["f"], idx)]
    mcfg = [meter_mod.active((r[2].get("meter") or {})) and (r[2].get("meter") or {}) for r in refs if r]
    key = dash_data.cache_key(target, t, [[r[0], r[1], _unit_of(r[2]), r[2].get("meter")] if r else None for r in refs])
    # Öffnen mehrere Geräte dasselbe Dashboard gleichzeitig, rechnet nur der erste Aufruf, die anderen warten auf ihn
    lk = (id(asyncio.get_running_loop()), key)
    lock = _dash_locks.setdefault(lk, asyncio.Lock())
    try:
        async with lock:
            hit = dash_data.cache_get(key, now)
            return hit if hit is not None else await _dash_compute(target, t, refs, mcfg, key, now)
    finally:
        if not lock.locked():
            _dash_locks.pop(lk, None)


_dash_locks: dict = {}


async def _dash_compute(target: int, t: dict, refs: list, mcfg: list, key: str, now: float) -> dict:
    try:
        if t["kind"] == "timeline":
            res = await _dash_timeline(target, t, refs, now)
        elif refs[0] is None:
            res = {"error": "Variable nicht gefunden"}
        elif t["kind"] == "bars":
            res = await _dash_bars(target, t, refs[0], mcfg[0], now)
        else:
            res = await _dash_heatmap(target, t, refs[0], mcfg[0], now)
    except HTTPException as e:
        if e.status_code == 400:   # eine langsame/fehlerhafte Kachel soll nicht bei jedem Abruf alle anderen ausbremsen
            dash_data.cache_put(key, {"error": str(e.detail)}, 120, now)
        raise
    if all(refs):
        dash_data.cache_put(key, res, dash_data.ttl(t), now)
    return res


async def _dash_bars(target, t, ref, mcfg, now):
    c, m, v = ref
    per, n, cmp_ = t["period"], t["count"], t["compare"]
    try:
        q0, q1 = dash_data.bar_range(per, n, cmp_, mcfg or None, now)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if mcfg:
        bars = (await _consumption(target, c, m, [v["name"]], q0, q1, per)).get(v["name"], [])
    else:
        bucket = 3600 if per in ("stunde", "tag", "woche") else 86400
        data, _ = await _history(target, c, m, [v["name"]], q0, min(q1, now + 60), max(1, (q1 - q0) / bucket))
        bars = dash_data.mean_bars(data.get(v["name"], []), meter_mod.bounds(q0, q1, per))
    return {**dash_data.split_bars(bars, n, cmp_), "mode": "meter" if mcfg else "mean", "unit": _unit_of(v)}


async def _dash_heatmap(target, t, ref, mcfg, now):
    c, m, v = ref
    end = meter_mod.bounds(now, now, "stunde")[0]   # nur volle Stunden, die laufende würde das Mittel drücken
    start = end - t["weeks"] * 7 * 86400
    if mcfg:
        vals, a = [], start
        while a < end:   # in Stücken: _consumption liefert höchstens 2000 Balken (12 Wochen = 2016 Stunden)
            b = min(end, a + 4 * 7 * 86400)
            bars = (await _consumption(target, c, m, [v["name"]], a, b, "stunde")).get(v["name"], [])
            vals += [(x[0], x[2]) for x in bars]
            a = b
    else:
        data, _ = await _history(target, c, m, [v["name"]], start, end, max(1, (end - start) / 3600))
        vals = [(p[0] / 1000, p[1]) for p in data.get(v["name"], [])]
    return {"m": dash_data.heatmap(vals), "mode": "meter" if mcfg else "mean", "unit": _unit_of(v)}


def _max_gap(conn: dict, var: dict, bucket: int, target: int) -> float | None:
    """Ab welcher Lücke (s) in der Datenbank ein Zustand als unbekannt gilt; None = nie (nur bei Änderung, ohne Pflichtwert)."""
    on_change, _, heartbeat = collector_mod.write_policy(conn, var)
    if on_change and heartbeat <= 0:
        return None
    gap = max(3 * collector_mod.var_interval(conn, var), 2 * heartbeat if on_change else 0, 2 * bucket, 60)
    if ((store.get_target(target) or {}).get("params") or {}).get("ret_enabled"):
        gap = max(gap, 2 * 3600)   # verdichtete Werte liegen bis zu einer Stunde auseinander
    return gap


async def _dash_timeline(target, t, refs, now):
    rng = t["range_s"]
    # höchstens 5 min, sonst verschwinden bei langen Zeiträumen die einzelnen Starts
    bucket = max(1, min(300, int(rng / dash_mod.TIMELINE_POINTS)))
    start = now - rng
    q0 = (start - max(rng * 0.25, 3600)) // bucket * bucket   # davor: Zustand am Anfang (Aufzeichnung bei Änderung)
    groups = {}
    for i, r in enumerate(refs):
        if r:
            groups.setdefault((r[0], r[1]), []).append((i, r[2]["name"]))
    conns = {c["name"]: c for c in store.list_connections()}
    gaps = [_max_gap(conns[r[0]], r[2], bucket, target) if r else None for r in refs]
    rows = [{"error": "Variable nicht gefunden"} if r is None else None for r in refs]
    for (c, m), lst in groups.items():
        t_ = store.get_target(target)
        if not t_:
            raise HTTPException(404, "Datenbank nicht gefunden")
        tgt = TARGET_TYPES[t_["type"]](t_["params"])
        try:
            data = await _db_run(tgt, tgt.history, m, c, sorted({f for _, f in lst}), q0, now, bucket, "stats")
        except Exception as e:
            raise _db_http(e) from None
        finally:
            tgt.close()
        for i, f in lst:
            rows[i] = dash_data.timeline(data.get(f, []), start, now, bucket, t.get("thr", 0.5), gaps[i])
    return {"rows": rows, "start": start * 1000, "end": now * 1000, "bucket_s": bucket}


# ---------- Verbrauchsberichte (CSV/PDF) ----------
class ReportIn(BaseModel):
    id: str = PField("", max_length=20)
    name: str = PField(max_length=100)
    enabled: bool = True
    target: int
    items: list[int] = PField(min_length=1, max_length=report_mod.MAX_ITEMS)
    kind: str = PField("monat", pattern=r"^(tag|woche|monat|jahr)$")
    send: bool = False
    hour: int = PField(6, ge=0, le=23)
    formats: list[str] = PField(["pdf"], max_length=2)
    channels: list[str] = PField([], max_length=20)
    lang: str = PField("", max_length=10)


def _report_clean(d: dict) -> dict:
    var_ids = {v["id"] for c in store.list_connections() for v in store.list_variables(c["id"])}
    tids = {t["id"] for t in store.list_targets() if TARGET_TYPES.get(t["type"]) and TARGET_TYPES[t["type"]].supports_history}
    chans = {str(c.get("id")) for c in notify.get_cfg()["channels"]}
    try:
        return report_mod.clean(d, var_ids, tids, chans, set(i18n.languages()))
    except ValueError as e:
        raise HTTPException(400, str(e))


def _report_next(rep: dict, st: dict, now: float) -> float | None:
    """Nächster geplanter Versand (Unix-Sekunden) oder None."""
    if not (rep.get("enabled") and rep.get("send")):
        return None
    t_send, a, _ = report_mod.send_time(rep, now)
    if st.get("sent") != report_mod.period_key(rep["kind"], a) and t_send >= float(st.get("armed") or 0):
        key = report_mod.period_key(rep["kind"], a)
        return max(t_send, float(st.get("retry_at") or 0) if st.get("fail_key") == key else 0)
    _, cur_end = report_mod.period(rep["kind"], datetime.fromtimestamp(now).date())
    return cur_end.timestamp() + rep["hour"] * 3600


@app.get("/api/reports")
def reports_list():
    now = time.time()
    out = []
    for r in report_mod.get_reports():
        st = report_mod.state(r["id"])
        out.append({**r, "state": {k: st.get(k) for k in ("sent", "sent_at", "error", "error_at", "retry_at")},
                    "next": _report_next(r, st, now)})
    return {"reports": out, "max_items": report_mod.MAX_ITEMS,
            "channels": [{"id": c.get("id"), "name": c.get("name"), "type": c.get("type"), "enabled": c.get("enabled", True)}
                         for c in notify.get_cfg()["channels"]]}


@app.post("/api/reports")
def reports_save(r: ReportIn):
    rep = _report_clean(r.model_dump())
    try:
        report_mod.upsert(rep)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"id": rep["id"]}


@app.delete("/api/reports/{rid}")
def reports_delete(rid: str):
    report_mod.delete(rid)
    return {"ok": True}


class ReportRun(BaseModel):
    id: str = PField("", max_length=20)
    report: ReportIn | None = None      # ungespeicherter Bericht (Vorschau aus dem Dialog)
    date: str = PField("", pattern=r"^(\d{4}-\d{2}-\d{2})?$")   # ein Tag im gewünschten Zeitraum, leer = letzter abgeschlossener
    kind: str = PField("", pattern=r"^(|tag|woche|monat|jahr)$")
    format: str = PField("pdf", pattern=r"^(pdf|csv)$")
    lang: str = PField("", max_length=10)


def _report_for(q: ReportRun) -> tuple[dict, datetime, datetime]:
    if q.report is not None:
        rep = _report_clean(q.report.model_dump())
    else:
        rep = report_mod.get_report(q.id)
        if not rep:
            raise HTTPException(404, "Bericht nicht gefunden")
    if q.kind:
        rep = {**rep, "kind": q.kind}
    if q.date:
        try:
            d = datetime.strptime(q.date, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(400, "Ungültiges Datum")
        if not 2000 <= d.year <= 2100:
            raise HTTPException(400, "Ungültiges Datum")
        a, b = report_mod.period(rep["kind"], d)
    else:
        a, b = report_mod.last_completed(rep["kind"])
    return rep, a, b


@app.post("/api/reports/render")
async def reports_render(q: ReportRun):
    rep, a, b = _report_for(q)
    lang = q.lang if q.lang in i18n.languages() else report_mod.report_lang(rep)
    try:
        data = await run_in_threadpool(report_mod.build, rep, a, b)
        content = await run_in_threadpool(report_mod.render, data, q.format, lang, VERSION)
    except report_mod.ReportError as e:
        raise HTTPException(400, str(e))
    name = report_mod.filename(data, q.format, lang)
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "_")
    from urllib.parse import quote as _quote
    return Response(content, media_type="application/pdf" if q.format == "pdf" else "text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{_quote(name)}"})


@app.post("/api/reports/{rid}/send")
async def reports_send(rid: str, q: ReportRun | None = None):
    q = q or ReportRun()
    q.id, q.report = rid, None
    rep, a, b = _report_for(q)
    try:
        res = await run_in_threadpool(report_mod.send, rep, a, b, VERSION)
    except report_mod.ReportError as e:
        raise HTTPException(400, str(e))
    return {"result": res}


# ---------- Benachrichtigung ----------
class BufferSettings(BaseModel):
    max_mb: float = PField(3072, ge=10, le=1_000_000)
    warn_pct: float = PField(80, ge=1, le=100)


@app.get("/api/buffer")
def get_buffer():
    return {**targets_mod.buffer_settings(), "dir": targets_mod.buffer_dir(), **targets_mod.buffer_space()}


@app.put("/api/buffer")
def put_buffer(b: BufferSettings):
    store.set_setting("buffer", b.model_dump())
    targets.reload()
    return {"ok": True}


@app.get("/api/notify")
def get_notify():
    return {**notify.masked_cfg(), "monitor": monitor.snapshot(),
            "alarms": [{**r, "text": alarms_mod.describe(r)} for r in alarms_mod.get_rules()],
            "alarm_state": monitor.alarm_snapshot(),
            "anomalies": anomaly_mod.get_rules(),
            "anomaly_state": monitor.anomaly_snapshot(),
            "channel_types": {k: {"label": v["label"], "fields": [f.to_dict() for f in v["fields"]]}
                              for k, v in notify.CHANNEL_TYPES.items()}}


class NotifySettings(BaseModel):
    enabled: bool = True
    delay_min: float = PField(5, ge=0)
    recovery: bool = True
    repeat_h: float = PField(0, ge=0)
    db_warn_pct: float | None = PField(None, ge=0, le=100)   # 0 = aus; fehlt das Feld, bleibt der Wert
    lang: str = PField("de", pattern=r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")


class ChannelIn(BaseModel):
    id: str | None = None
    name: str
    type: str
    enabled: bool = True
    params: dict[str, Any] = {}


def _check_channel(ch: ChannelIn):
    t = notify.CHANNEL_TYPES.get(ch.type)
    if not t:
        raise HTTPException(400, "Unbekannter Kanal")
    for f in t["fields"]:
        if f.required and not str(ch.params.get(f.key, "")).strip():
            raise HTTPException(400, f"Feld '{f.label}' fehlt")


@app.put("/api/notify/settings")
def put_notify_settings(s_: NotifySettings):
    cfg = notify.get_cfg()
    cfg.update(s_.model_dump(exclude_none=True))
    notify.save_cfg(cfg)
    return {"ok": True}


@app.post("/api/notify/channels")
def save_channel(ch: ChannelIn):
    _check_channel(ch)
    cfg = notify.get_cfg()
    old = next((c for c in cfg["channels"] if ch.id and c["id"] == ch.id), None)
    try:
        new = notify.merge_channel(ch.model_dump(), old)
    except secretutil.SecretReuseError as e:
        raise HTTPException(400, str(e))
    cfg["channels"] = [c for c in cfg["channels"] if c["id"] != new["id"]] + [new]
    notify.save_cfg(cfg)
    return {"id": new["id"]}


@app.delete("/api/notify/channels/{chid}")
def delete_channel(chid: str):
    cfg = notify.get_cfg()
    cfg["channels"] = [c for c in cfg["channels"] if c["id"] != chid]
    notify.save_cfg(cfg)
    return {"ok": True}


class AlarmIn(BaseModel):
    id: str | None = PField(None, max_length=16, pattern=r"^[0-9a-f]*$")
    name: str = PField(max_length=100)
    enabled: bool = True
    vid: int
    op: str
    limit: float | str | None = None
    hyst: float = 0
    delay_min: float = PField(0, ge=0, le=7 * 24 * 60)
    window_from: str = ""
    window_to: str = ""


@app.post("/api/notify/alarms")
def save_alarm(a: AlarmIn):
    try:
        rule = alarms_mod.clean_rule(a.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not store.get_variable(rule["vid"]):
        raise HTTPException(400, "Variable nicht gefunden")
    rules = alarms_mod.get_rules()
    if not any(r["id"] == rule["id"] for r in rules) and len(rules) >= alarms_mod.MAX_RULES:
        raise HTTPException(400, f"Höchstens {alarms_mod.MAX_RULES} Regeln")
    alarms_mod.save_rules([r for r in rules if r["id"] != rule["id"]] + [rule])
    monitor.reset_alarm(rule["id"])   # geänderte Regel beginnt von vorn
    return {"id": rule["id"]}


@app.delete("/api/notify/alarms/{rid}")
def delete_alarm(rid: str):
    alarms_mod.save_rules([r for r in alarms_mod.get_rules() if r["id"] != rid])
    monitor.reset_alarm(rid)
    return {"ok": True}


# ---------- Anomalie-Erkennung ----------
class AnomalyIn(BaseModel):
    id: str | None = PField(None, max_length=16, pattern=r"^[0-9a-f]*$")
    name: str = PField(max_length=100)
    enabled: bool = True
    vid: int
    mode: str = PField("level", max_length=10)
    ref_vid: int | None = None
    ref_min: float = 0
    on_above: float = 0
    slot_min: int = 60
    profile: str = PField("day", max_length=10)
    direction: str = PField("both", max_length=5)
    k: float = 4
    min_dev: float | None = None
    slots: int = 2
    learn_days: int = 28
    min_samples: int = 5
    window_from: str = PField("", max_length=5)
    window_to: str = PField("", max_length=5)


def _anomaly_rule(rid: str) -> dict:
    r = next((x for x in anomaly_mod.get_rules() if x["id"] == rid), None)
    if not r:
        raise HTTPException(404, "Regel nicht gefunden")
    return r


@app.post("/api/notify/anomalies")
def save_anomaly(a: AnomalyIn):
    try:
        rule = anomaly_mod.clean_rule(a.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    for vid in (rule["vid"], rule.get("ref_vid")):
        if vid and not store.get_variable(vid):
            raise HTTPException(400, "Variable nicht gefunden")
    rules = anomaly_mod.get_rules()
    if not any(r["id"] == rule["id"] for r in rules) and len(rules) >= anomaly_mod.MAX_RULES:
        raise HTTPException(400, f"Höchstens {anomaly_mod.MAX_RULES} Regeln")
    anomaly_mod.save_rules([r for r in rules if r["id"] != rule["id"]] + [rule])
    # Gelerntes Profil bleibt, solange Variable/Art/Raster/Profil gleich bleiben (Fingerabdruck im Zustand)
    return {"id": rule["id"]}


@app.delete("/api/notify/anomalies/{rid}")
def delete_anomaly(rid: str):
    anomaly_mod.save_rules([r for r in anomaly_mod.get_rules() if r["id"] != rid])
    monitor.anomaly.reset(rid, forget=True)
    return {"ok": True}


@app.post("/api/notify/anomalies/{rid}/reset")
def reset_anomaly(rid: str):
    _anomaly_rule(rid)
    monitor.anomaly.reset(rid, forget=True)
    return {"ok": True}


@app.get("/api/notify/anomalies/{rid}/profile")
def anomaly_profile(rid: str):
    return monitor.anomaly.profile(_anomaly_rule(rid), time.time())


class AnomalyLearn(BaseModel):
    target: int


def _var_series(vid: int):
    """(verbindungsname, measurement, feld) einer Variable für den Verlauf."""
    v = store.get_variable(vid)
    c = store.get_connection(v["connection_id"]) if v else None
    if not v or not c:
        raise HTTPException(400, "Variable nicht gefunden")
    return c["name"], v.get("measurement") or c.get("measurement") or c["name"], v["name"]


@app.post("/api/notify/anomalies/{rid}/learn")
async def learn_anomaly(rid: str, q: AnomalyLearn):
    r = _anomaly_rule(rid)
    t = store.get_target(q.target)
    if not t or q.target not in _history_target_ids():
        raise HTTPException(400, "Datenbank ohne Verlauf")
    now = time.time()
    slot_s = r["slot_min"] * 60
    end = anomaly_mod.slot_of(now, slot_s)[0]
    start = end - r["learn_days"] * 86400
    bucket = 60 if r["mode"] == "cycles" else slot_s
    agg = "max" if r["mode"] == "cycles" else "mean"

    def fetch(vid):
        conn, meas, field = _var_series(vid)
        tgt = TARGET_TYPES[t["type"]](t["params"])
        try:
            out = []
            a = start
            while a < end:   # wochenweise, damit einzelne Abfragen klein bleiben
                b = min(end, a + 7 * 86400)
                out += tgt.history(meas, conn, [field], a, b - 0.001, bucket, agg).get(field, [])
                a = b
            return out
        finally:
            tgt.close()

    try:
        series = await run_in_threadpool(fetch, r["vid"])
        ref = await run_in_threadpool(fetch, r["ref_vid"]) if r.get("ref_vid") else None
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, diag.redact(f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}")[:500])
    n = monitor.anomaly.learn_history(r, series, ref, bucket, now)
    return {"samples": n, "learn_pct": monitor.anomaly.learn_pct(r, monitor.anomaly.state(r))}


@app.post("/api/notify/test")
async def test_channel(ch: ChannelIn):
    _check_channel(ch)
    old = next((c for c in notify.get_cfg()["channels"] if ch.id and c["id"] == ch.id), None)
    try:
        full = notify.merge_channel(ch.model_dump(), old)
    except secretutil.SecretReuseError as e:
        raise HTTPException(400, str(e))
    res = await run_in_threadpool(notify.send, [full], "Datencollector: Testnachricht",
                                  "Wenn du das liest, funktioniert die Benachrichtigung. 👍")
    r = res.get(full["name"], "?")
    return {"ok": r == "ok", "result": r}


def _strip_conn_secrets(c):
    cls = REGISTRY.get(c["type"])
    secret = {f.key for f in (cls.connection_fields if cls else []) if f.type == "password"} | {"password", "token", "headers"}
    c["params"] = {k: v for k, v in c["params"].items() if k not in secret}
    return c


@app.get("/api/export")
def export():
    """Konfiguration ohne Passwörter, Tokens und HTTP-Header (die nach dem Import neu eingeben)."""
    data = store.export_all()
    data["connections"] = [_strip_conn_secrets(c) for c in data.get("connections", [])]
    data["note"] = "Ohne Passwörter/Tokens – nach dem Import in den Verbindungen, Datenbanken und Kanälen neu eintragen."
    return JSONResponse(data, headers={"Content-Disposition": "attachment; filename=datacollector-config.json"})


@app.post("/api/import")
def import_cfg(data: dict, replace: bool = False):
    manager.stop_all()
    store.import_all(data, replace=replace)
    targets.reload()
    manager.start_all()
    return {"ok": True}


# ---------- Sicherungen der Konfiguration (nur Admin) ----------
class BackupSettings(BaseModel):
    enabled: bool = True
    hour: int = PField(3, ge=0, le=23)
    keep: int = PField(14, ge=1, le=365)


def _backup_err(e):
    if isinstance(e, FileNotFoundError):
        raise HTTPException(404, "Sicherung nicht gefunden")
    if isinstance(e, backup.BackupError):
        raise HTTPException(400, str(e))
    log.error("Sicherung: %s", e)
    raise HTTPException(500, "Sicherung fehlgeschlagen – Details im Protokoll")


@app.get("/api/backups")
def backups_list():
    return {**backup.state(), "items": backup.list_backups()}


@app.post("/api/backups")
def backups_create():
    try:
        return backup.create("manuell")
    except Exception as e:
        _backup_err(e)


@app.put("/api/backups/settings")
def backups_settings(b: BackupSettings):
    backup.save_cfg(b.enabled, b.hour, b.keep)
    return backup.state()


@app.post("/api/backups/upload")
async def backups_upload(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > backup.MAX_UPLOAD:
            raise HTTPException(413, "Datei zu groß")
    data = bytes(data)
    try:
        if data[:4] == b"PK\x03\x04":      # verschlüsselte Sicherung vom zusätzlichen Ziel (.db.zip)
            pw = request.headers.get("X-Backup-Passphrase") or remote_backup.passphrase()
            data = await run_in_threadpool(remote_backup.decrypt, data, pw, backup.MAX_UPLOAD)
        return await run_in_threadpool(backup.save_upload, data)
    except remote_backup.RemoteError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        _backup_err(e)


# ---------- Zusätzliches Sicherungsziel (SMB, S3, WebDAV) ----------
class RemoteBackupIn(BaseModel):
    enabled: bool = False
    type: str
    params: dict = {}
    keep: int = PField(30, ge=1, le=365)
    encrypt: bool = True
    passphrase: str = PField("", max_length=500)


@app.get("/api/backups/remote")
def backups_remote_get():
    return {"types": {k: {"label": v["label"], "fields": [f.to_dict() for f in v["fields"]]}
                      for k, v in remote_backup.TYPES.items()},
            "cfg": remote_backup.masked_cfg(), "state": remote_backup.state(), "min_passphrase": remote_backup.MIN_PASS}


@app.put("/api/backups/remote")
def backups_remote_save(b: RemoteBackupIn):
    try:
        return remote_backup.save(b.model_dump())
    except (remote_backup.RemoteError, secretutil.SecretReuseError) as e:
        raise HTTPException(400, str(e))


@app.post("/api/backups/remote/test")
def backups_remote_test(b: RemoteBackupIn):
    try:
        return remote_backup.test(b.model_dump())
    except (remote_backup.RemoteError, secretutil.SecretReuseError) as e:
        raise HTTPException(400, str(e))


@app.post("/api/backups/remote/sync")
def backups_remote_sync():
    try:
        return remote_backup.sync()
    except remote_backup.RemoteError as e:
        raise HTTPException(400, str(e))


@app.get("/api/backups/{name}")
def backups_download(name: str, request: Request):
    try:
        p = backup.path_for_download(name)
    except Exception as e:
        _backup_err(e)
    auth.audit(_user(request)["username"], "Sicherung heruntergeladen", name)
    return FileResponse(p, media_type="application/vnd.sqlite3", filename=name)


@app.delete("/api/backups/{name}")
def backups_delete(name: str):
    try:
        backup.delete(name)
    except Exception as e:
        _backup_err(e)
    return {"ok": True}


def _before_restore():
    manager.stop_all()          # schreibt auch die Zählerstände weg


def _after_restore():
    meter_mod.clear_cache()
    manager._last_written.clear()
    targets.reload()
    manager.start_all()
    adcheck.kick()              # Benutzer/Sperren stammen aus der Sicherung: Domänenbenutzer sofort neu prüfen


@app.post("/api/backups/{name}/restore")
def backups_restore(name: str):
    try:
        return backup.restore(name, before=_before_restore, after=_after_restore)
    except Exception as e:
        _backup_err(e)


def _alarm_feed() -> list[dict]:
    """Offene Meldungen für /api/v1/alarms (Android-App): Grenzwert-Alarme, Anomalien und Störungen."""
    names = {}
    for c in store.list_connections():
        for v in store.list_variables(c["id"]):
            names[v["id"]] = (c["name"], v["name"], _unit_of(v))
    out = []
    snap = monitor.alarm_snapshot()
    for r in alarms_mod.get_rules():
        s = snap.get(r["id"]) or {}
        if s.get("status") != "Alarm":
            continue
        cn, vn, unit = names.get(r["vid"], (None, None, ""))
        out.append({"key": f"limit:{r['id']}", "kind": "limit", "name": r["name"], "connection": cn, "variable": vn,
                    "value": s.get("value"), "unit": unit, "since": s.get("came"),
                    "detail": alarms_mod.describe(r, unit)})
    asnap = monitor.anomaly_snapshot()
    for r in anomaly_mod.get_rules():
        s = asnap.get(r["id"]) or {}
        if s.get("status") != "Alarm":
            continue
        cn, vn, unit = names.get(r["vid"], (None, None, ""))
        last = s.get("last") or {}
        out.append({"key": f"anomaly:{r['id']}", "kind": "anomaly", "name": r["name"], "connection": cn, "variable": vn,
                    "value": last.get("q"), "unit": unit, "since": s.get("came"), "detail": None})
    states = _monitor_states()
    for key, mins in (monitor.snapshot().get("disturbed") or {}).items():
        name, bad, err = states.get(key, (key, False, None))[:3]
        if not bad:
            continue
        out.append({"key": f"fault:{key}", "kind": "fault", "name": name, "connection": None, "variable": None,
                    "value": None, "unit": "", "since": time.time() - float(mins) * 60,
                    "detail": diag.redact(str(err))[:300] if err else None})
    return out


api_v1.bind(manager=manager, history=_history, stored_fields=_stored_fields, extremes=_extremes, consumption=_consumption, unit_of=_unit_of,
            target_types=TARGET_TYPES, version=VERSION, alarm_feed=_alarm_feed,
            targets_diag=targets.diagnostics)
app.include_router(api_v1.router)
try:   # MCP-Server (/mcp); fehlt das Paket, läuft der Rest trotzdem
    from . import mcp_server
    mcp_server.bind(version=VERSION, manager=manager, targets_diag=targets.diagnostics, alarm_snapshot=monitor.alarm_snapshot,
                    registry=REGISTRY, mask=_mask, clean=_clean, ConnectionIn=ConnectionIn, VariableIn=VariableIn,
                    create_conn=create_conn, update_conn=update_conn, sql_guard=_sql_guard, check_var=_check_var,
                    var_data=_var_data, browse=browse_connection, check_variables=check_variables,
                    save_dashboard=_dash_save, history_targets=_history_target_ids)
    _mcp_app = mcp_server.app
except Exception as _e:  # noqa: BLE001
    log.error("MCP-Server nicht verfügbar: %s", _e)

    class _NoMcp:
        async def __call__(self, scope, receive, send):
            await JSONResponse({"detail": "MCP-Server nicht verfügbar"}, status_code=503)(scope, receive, send)
    _mcp_app = _NoMcp()
app.router.routes.append(Route("/mcp", endpoint=_mcp_app))
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(os.path.join(STATIC, "favicon.ico"), media_type="image/x-icon",
                        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"), headers={"Cache-Control": "no-cache"})


@app.get("/login")
def login_page():
    return FileResponse(os.path.join(STATIC, "login.html"), headers={"Cache-Control": "no-cache"})


@app.get("/api-docs", include_in_schema=False)
def api_docs_page():
    return FileResponse(os.path.join(STATIC, "apidocs.html"), headers={"Cache-Control": "no-cache"})


@app.get("/docs", include_in_schema=False)
def api_docs_redirect():
    return RedirectResponse("/api-docs", status_code=307)


_OPENAPI_V1 = None


@app.get("/api/v1/openapi.json", include_in_schema=False)
def openapi_v1():
    """OpenAPI-Schema nur der stabilen Endpunkte (/api/v1, /health, /metrics)."""
    global _OPENAPI_V1
    if _OPENAPI_V1 is None:
        from fastapi.openapi.utils import get_openapi
        routes = list(api_v1.router.routes) + [r for r in app.routes if getattr(r, "path", "") in ("/health", "/metrics")]
        spec = get_openapi(title="Datencollector API", version=VERSION, routes=routes, description=api_v1.DESCRIPTION,
                           servers=[{"url": "/"}])
        spec.setdefault("components", {})["securitySchemes"] = {
            "token": {"type": "http", "scheme": "bearer", "description": "API token (dct_…), created by an admin under Users → API tokens"},
            "basic": {"type": "http", "scheme": "basic", "description": "Username and password (scripts only)"},
        }
        spec["security"] = [{"token": []}, {"basic": []}]
        for p in ("/health", "/metrics"):
            for op in spec["paths"].get(p, {}).values():
                op["tags"] = ["monitoring"]
        _OPENAPI_V1 = spec
    return _OPENAPI_V1


@app.get("/ansicht")
def viewer_page():
    return FileResponse(os.path.join(STATIC, "ansicht.html"), headers={"Cache-Control": "no-cache"})


@app.get("/dashboard")
def dashboard_page():
    return FileResponse(os.path.join(STATIC, "dashboard.html"), headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    return FileResponse(os.path.join(STATIC, "manifest.webmanifest"), media_type="application/manifest+json",
                        headers={"Cache-Control": "no-cache"})


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    # Liegt im Wurzelpfad, damit der Service Worker die ganze Oberfläche abdeckt (Geltungsbereich "/")
    return FileResponse(os.path.join(STATIC, "sw.js"), media_type="text/javascript",
                        headers={"Cache-Control": "no-cache"})


# ---------- Updates ----------
@app.get("/api/changelog")
def api_changelog():
    return updates.changelog()


@app.get("/api/update")
def api_update():
    return updates.state()


@app.post("/api/update/check")
async def api_update_check():
    return await run_in_threadpool(updates.check)


class UpdateSettings(BaseModel):
    enabled: bool


@app.put("/api/update/settings")
def api_update_settings(s: UpdateSettings):
    updates.set_enabled(s.enabled)
    return updates.state()


@app.post("/api/update/install")
def api_update_install():
    try:
        updates.install(os.path.dirname(os.path.abspath(os.environ.get("COLLECTOR_DB", "/data/collector.db"))))
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return updates.state()
