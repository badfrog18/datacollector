"""Zugriffsschutz: Die Middleware auth_mw läuft vor jedem Endpunkt und entscheidet, ob er aufgerufen werden darf.

Die Rechte stehen als Listen aus Methode und Pfad-Muster an einer Stelle, statt verteilt an den Endpunkten.
Neue Endpunkte hier einordnen. Ohne Eintrag gilt: nur angemeldet, für Admin und Bearbeiter, nicht für Betrachter.
"""
from __future__ import annotations

import base64
import logging
import os
import re
import time

from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse

from .. import apitokens, auth, health as health_mod
from . import dbquery

log = logging.getLogger("datacollector")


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
ADMIN_ONLY = [("*", r"/api/users.*"), ("*", r"/api/auth/.*"), ("GET", r"/api/audit.*"), ("*", r"/api/log/settings"),
              ("POST", r"/api/targets.*"), ("PUT", r"/api/targets/.*"), ("DELETE", r"/api/targets/.*"),
              ("POST", r"/api/migration/.*"),
              ("*", r"/api/notify.*"), ("PUT", r"/api/buffer"), ("GET", r"/api/export"), ("POST", r"/api/import"),
              ("*", r"/api/web-access"), ("*", r"/api/update.*"), ("*", r"/api/backups.*"),
              ("*", r"/api/monitoring.*"), ("*", r"/api/tokens.*"),
              ("POST", r"/api/reports"), ("DELETE", r"/api/reports/[^/]+"), ("POST", r"/api/reports/[^/]+/send")]
# Aufrufe, die nur lesen, obwohl sie POST sind (nicht ins Änderungsprotokoll)
READ_POSTS = [r"/api/history", r"/api/history/consumption", r"/api/views/\d+/history", r"/api/connections/\d+/test", r"/api/connections/\d+/browse",
              r"/api/connections/\d+/check-addresses",
              r"/api/targets/test", r"/api/notify/test", r"/api/auth/ldap/test", r"/api/login", r"/api/logout",
              r"/api/connections/\d+/ets-import", r"/api/connections/\d+/diagnose", r"/api/connections/diagnose",
              r"/api/backups/remote/test", r"/api/targets/\d+/retention/preview", r"/api/migration/preview", r"/api/reports/render",
              r"/api/dashboards/[^/]+/spark", r"/mcp"]   # /mcp: Konfig-Werkzeuge prüfen Schreibrecht und protokollieren selbst
# Davon darf ein API-Token mit Umfang "read" nur aufrufen, was wirklich nur liest. Tests (Verbindung, Datenbank,
# Benachrichtigung, Sicherungsziel) gehören nicht dazu: sie bauen Verbindungen zu frei wählbaren Adressen auf,
# verschicken Nachrichten oder legen beim Ziel etwas an (Testpunkt, Tabelle, Testdatei).
TOKEN_READ_POSTS = [r"/api/history", r"/api/history/consumption", r"/api/views/\d+/history", r"/api/dashboards/[^/]+/spark",
                    r"/api/reports/render", r"/api/targets/\d+/retention/preview", r"/api/migration/preview", r"/api/logout", r"/mcp"]
# Größte Anfrage: ohne Anmeldung erreichbare Aufrufe (Anmeldung, Ersteinrichtung), Betrachter (nur Abfragen),
# Datei-Uploads (größter: Sicherung mit 64 MB) und alle übrigen
MAX_PUBLIC_BODY = 64 * 1024
MAX_VIEWER_BODY = 1024 * 1024
MAX_JSON_BODY = 16 * 1024 * 1024
MAX_BODY = 70 * 1024 * 1024
UPLOADS = [r"/api/backups/upload", r"/api/import", r"/api/connections/\d+/ets-import"]


def _match(rules, method, path):
    """Passt Methode und Pfad auf eine der Regeln? Das Muster muss den ganzen Pfad treffen."""
    return any((m == "*" or m == method) and re.fullmatch(rx, path) for m, rx in rules)


def _body_limit(path: str) -> int:
    """Größte erlaubte Anfrage für diesen Pfad (Betrachter siehe _auth_mw)."""
    if path in PUBLIC_PATHS:
        return MAX_PUBLIC_BODY
    return MAX_BODY if any(re.fullmatch(rx, path) for rx in UPLOADS) else MAX_JSON_BODY


class BodyLimit:
    """Zählt die Bytes einer Anfrage beim Lesen mit und bricht mit 413 ab. Content-Length allein reicht nicht: Eine
    Anfrage in Stücken (Transfer-Encoding: chunked) hat keines und füllte sonst den Arbeitsspeicher.

    Äußerste Schicht (reines ASGI). Die Grenze steht in scope["dc_body"], damit _auth_mw sie je Rolle senken kann."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        state = scope["dc_body"] = {"limit": _body_limit(scope["path"]), "read": 0, "over": False, "sent": False}

        async def counted():
            msg = await receive()
            if msg["type"] == "http.request":
                state["read"] += len(msg.get("body") or b"")
                if state["read"] > state["limit"]:
                    state["over"] = True
                    raise HTTPException(413, "Anfrage zu groß")
            return msg

        async def guarded(msg):
            # Was der Endpunkt aus dem Abbruch gemacht hat (z. B. 400 „kein JSON“), durch 413 ersetzen
            if state["over"] and not state["sent"]:
                return
            state["sent"] = True
            await send(msg)

        try:
            await self.app(scope, counted, guarded)
        except Exception:
            if not state["over"] or state["sent"]:
                raise
        if state["over"] and not state["sent"]:
            await JSONResponse({"detail": "Anfrage zu groß"}, status_code=413,
                               headers={**SEC_HEADERS, "Cache-Control": "no-store", "Connection": "close"})(scope, receive, send)


def client_ip(request: Request) -> str:
    """IP-Adresse des Aufrufers."""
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


def token_user(request: Request, tok: str | None = None, via: str = "bearer"):
    """Authorization: Bearer dct_… (bzw. App-Cookie) -> Benutzer mit "_token" oder None (Fehlversuche sperren die IP)."""
    if tok is None:
        tok = health_mod.bearer(request.headers.get("authorization", ""))
    if not apitokens.looks_like(tok):
        return None
    key = f"token:{client_ip(request)}"
    if auth.locked(key):
        return None
    r = apitokens.check(tok, client_ip(request))
    if not r:
        # Echtes Token eines gesperrten Benutzers ist kein Rateversuch: sonst sperrt ein Skript mit so einem
        # Token alle anderen Token-Zugriffe von derselben Adresse (z. B. hinter einem Reverse-Proxy).
        if not apitokens.known(tok):
            auth.failed(key)
        return None
    auth.cleared(key)
    u, info = r
    return {**u, "_token": {**info, "via": via}}


def current_user(request: Request):
    """Benutzer der Anfrage bestimmen: Windows-Fenster, Sitzung, API-Token, App-Cookie, zuletzt Basic-Anmeldung."""
    if auth.local_token() and client_ip(request) in ("127.0.0.1", "::1") and \
            auth.same(request.cookies.get(LOCAL_COOKIE, ""), auth.local_token()):
        return auth.local_window_admin()
    u = auth.session_user(request.cookies.get(COOKIE))
    if u:
        return u
    u = token_user(request)
    if u:
        return u
    app_tok = request.cookies.get(APP_COOKIE)
    if app_tok:
        u = token_user(request, app_tok, via="app")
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
        ip = client_ip(request)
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
    # Ohne den Namen: Die Warnung bleibt im dauerhaften Log, und im Namensfeld landet manchmal ein Passwort.
    # Er steht nur im Änderungsprotokoll, das Admins vorbehalten ist.
    log.warning("Basic-Auth: zu viele Fehlversuche von %s – gesperrt für %d min", ip, auth.LOCK_S // 60)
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
    (r"/api/migration/start", "Übernahme alter Werte gestartet"), (r"/api/migration/stop", "Übernahme alter Werte angehalten"),
    (r"/api/buffer", "Puffer geändert"), (r"/api/log/settings", "Aufbewahrung der Logs geändert"), (r"/api/import", "Konfiguration eingespielt"),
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
    """Text fürs Änderungsprotokoll. Von hinten gesucht, weil die genaueren Muster weiter unten stehen."""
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
    """Hostname gegen ALLOWED_HOSTS prüfen (Schutz vor DNS-Rebinding). Lokale Zugriffe gehen immer."""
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


async def auth_mw(request: Request, call_next):
    """Middleware: Zugriff prüfen, danach Sicherheits-Header an jede Antwort hängen, auch an abgelehnte."""
    resp = await _auth_mw(request, call_next)
    for k, v in SEC_HEADERS.items():
        resp.headers.setdefault(k, v)
    if is_https(request):   # nur über HTTPS (direkt oder hinter Reverse-Proxy); über HTTP ignorieren Browser den Kopf
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    if request.scope["path"].startswith("/api/") or request.scope["path"] in ("/health", "/metrics"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


async def _auth_mw(request: Request, call_next):
    """Reihenfolge der Prüfungen: Hostname, Herkunft, Größe, Anmeldung, Rolle, Token-Umfang, CSRF.

    Erst danach läuft der Endpunkt. Erfolgreiche Änderungen landen im Änderungsprotokoll."""
    # Pfad aus dem Scope, nach dem auch der Router entscheidet. request.url setzt sich aus dem Host-Header zusammen.
    path, method = request.scope["path"], request.method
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
        if clen.isdigit() and int(clen) > _body_limit(path):   # BodyLimit zählt zusätzlich beim Lesen mit
            return JSONResponse({"detail": "Anfrage zu groß"}, status_code=413)
    if path in PUBLIC_PATHS or path.startswith("/static/"):
        return await call_next(request)
    user = await run_in_threadpool(current_user, request)
    if user is None:
        setup = not await run_in_threadpool(auth.auth_active)
        if path.startswith("/api/") or path == "/mcp":
            return JSONResponse({"detail": "Ersteinrichtung nötig" if setup else "Bitte anmelden", "setup": setup}, status_code=401,
                                headers={"WWW-Authenticate": "Bearer"} if path == "/mcp" else None)
        from urllib.parse import quote
        return RedirectResponse("/einrichtung" if setup else "/login?next=" + quote(path), status_code=303)
    role = user["role"]
    if role == "betrachter" and "dc_body" in request.scope:
        request.scope["dc_body"]["limit"] = min(request.scope["dc_body"]["limit"], MAX_VIEWER_BODY)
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
    dbquery.set_request_ctx(user)
    resp = await call_next(request)
    if method in ("POST", "PUT", "DELETE") and resp.status_code < 400 and not any(re.fullmatch(rx, path) for rx in READ_POSTS):
        who = user["username"] + (f" (Token „{tok['name']}“)" if tok else "")
        more = getattr(request.state, "audit_detail", "")   # setzt der Endpunkt, wenn die Werte wichtig sind
        await run_in_threadpool(auth.audit, who, _audit_text(path), f"{method} {path}" + (f": {more}" if more else ""))
    return resp


def user_of(request: Request):
    """Benutzer, den die Middleware an die Anfrage gehängt hat."""
    u = getattr(request.state, "user", None)
    if u is None:
        raise HTTPException(401, "Bitte anmelden")
    return u


def is_https(request: Request) -> bool:
    """Kommt die Anfrage über HTTPS, direkt oder über einen Reverse-Proxy?"""
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
