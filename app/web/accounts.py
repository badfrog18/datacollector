"""Konten: Ersteinrichtung, An- und Abmelden, eigenes Profil, Benutzerverwaltung, Domäne (LDAP), Web-Zugang unter Windows.

Welche Rolle welchen Aufruf darf, steht zentral in guard.py. Hier wird nur geprüft, was vom Inhalt abhängt.
"""
from __future__ import annotations

import sys
import time

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field as PField

from .. import adcheck, auth, i18n, logexport, store
from . import common, guard

router = APIRouter()


# ---------- Ersteinrichtung ----------
class SetupIn(BaseModel):
    code: str
    username: str
    password: str
    display: str = ""


@router.post("/api/setup")
async def api_setup(s_: SetupIn, request: Request):
    """Ersten Admin anlegen. Nur solange es keinen Benutzer gibt, und nur mit dem Einrichtungscode aus dem Log."""
    if await run_in_threadpool(auth.auth_active):
        raise HTTPException(400, "Die Einrichtung ist bereits abgeschlossen – bitte anmelden")
    key = f"setup:{guard.client_ip(request)}"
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
    auth.audit(name, "Ersteinrichtung: Admin angelegt", guard.client_ip(request))
    resp = JSONResponse({"ok": True})
    resp.set_cookie(guard.COOKIE, auth.new_session(uid), httponly=True, samesite="lax", max_age=int(auth.SESSION_S),
                    secure=guard.is_https(request))
    return resp


class LoginIn(BaseModel):
    username: str
    password: str


@router.post("/api/login")
async def api_login(li: LoginIn, request: Request):
    """Anmelden mit Benutzer und Passwort. Fehlversuche zählen je IP-Adresse und je Benutzer."""
    ip = guard.client_ip(request)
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
    resp.set_cookie(guard.COOKIE, tok, httponly=True, samesite="lax", secure=guard.is_https(request), max_age=int(auth.SESSION_S))
    return resp


@router.get("/api/login-info")
def login_info():
    """Für die Anmeldeseite (öffentlich): Ist die Domänen-Anmeldung eingeschaltet?"""
    return {"ldap": bool(auth.ldap_settings().get("enabled"))}


@router.post("/api/logout")
def api_logout(request: Request):
    """Sitzung auf dem Server beenden und Cookies löschen."""
    auth.end_session(request.cookies.get(guard.COOKIE))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(guard.COOKIE)
    resp.delete_cookie(guard.LOCAL_COOKIE)
    return resp


@router.get("/local-login")
def local_login(request: Request, t: str = ""):
    """Windows-Fenster: meldet sich mit dem nur im Programm bekannten Schlüssel an."""
    resp = RedirectResponse("/", status_code=303)
    if auth.local_token() and t and guard.client_ip(request) in ("127.0.0.1", "::1") and auth.same(t, auth.local_token()):
        resp.set_cookie(guard.LOCAL_COOKIE, t, httponly=True, samesite="strict")
    return resp


@router.get("/api/me")
def api_me(request: Request):
    """Angemeldeter Benutzer mit Rolle und dem, was die Oberfläche davon abhängig ein- oder ausblendet."""
    u = guard.user_of(request)
    return {"user": auth.public_user(u), "role": u["role"], "role_label": auth.ROLE_LABEL[u["role"]],
            "auth_active": auth.auth_active(), "ldap": bool(auth.ldap_settings().get("enabled")),
            "windows": sys.platform == "win32", "version": request.app.version,
            "can_change_password": u["source"] == "lokal" and u["id"] != 0 and not u.get("_token"), "lang": u.get("lang") or "",
            "app": (u.get("_token") or {}).get("via") == "app"}   # Android-App: kein Abmelden-Knopf


@router.get("/api/i18n")
def api_i18n():
    """Vorhandene Sprachen (öffentlich, auch für Anmeldeseite)."""
    return {"languages": i18n.languages(), "source": i18n.SOURCE}


class LangIn(BaseModel):
    lang: str = PField(pattern=r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")


@router.put("/api/me/lang")
def set_own_lang(l_: LangIn, request: Request):
    """Eigene Sprache speichern. Der Notfall-Zugang (id 0) hat keinen Datensatz, dort bleibt es ohne Wirkung."""
    u = guard.user_of(request)
    if l_.lang not in i18n.languages():
        raise HTTPException(400, "Unbekannte Sprache")
    if u["id"]:
        auth.update_user(u["id"], {"lang": l_.lang})
    return {"ok": True}


class PwChange(BaseModel):
    old: str
    new: str


@router.put("/api/me/password")
def change_own_pw(p_: PwChange, request: Request):
    """Eigenes Passwort ändern. Der Browser bekommt gleich eine neue Sitzung und bleibt angemeldet."""
    u = guard.user_of(request)
    if u["source"] != "lokal" or not u["id"]:
        raise HTTPException(400, "Das Passwort dieses Kontos wird hier nicht verwaltet")
    if not auth.check_pw(p_.old, u["pw_hash"]):
        raise HTTPException(400, "Bisheriges Passwort falsch")
    if auth.pw_problem(p_.new):
        raise HTTPException(400, auth.pw_problem(p_.new))
    auth.update_user(u["id"], {"pw_hash": auth.hash_pw(p_.new)})
    tok = auth.new_session(u["id"])
    resp = JSONResponse({"ok": True})
    resp.set_cookie(guard.COOKIE, tok, httponly=True, samesite="lax", max_age=int(auth.SESSION_S), secure=guard.is_https(request))
    return resp


# ---------- Benutzerverwaltung (Admin) ----------
class UserIn(BaseModel):
    username: str = ""
    display: str = ""
    password: str = ""
    role: str = "betrachter"
    enabled: bool = True
    views: list[int] = []


@router.get("/api/users")
def users_list():
    """Alle Benutzer, dazu die Ansichten für die Freigabe im Dialog."""
    return {"users": [auth.public_user(u) for u in auth.list_users()],
            "views": [{"id": v["id"], "name": v["name"], "shared": v["shared"]} for v in auth.list_views()],
            "env_admin": bool(auth.ENV_PASS)}


@router.post("/api/users")
def users_create(u: UserIn, request: Request):
    """Lokalen Benutzer anlegen."""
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


@router.put("/api/users/{uid}")
def users_update(uid: int, u: UserIn, request: Request):
    """Benutzer ändern. Bei Domänenbenutzern kommen Rolle und Passwort aus der Domäne und bleiben unberührt."""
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


@router.delete("/api/users/{uid}")
def users_delete(uid: int, request: Request):
    """Benutzer löschen, aber nie den letzten Admin und nie das eigene Konto."""
    ex = auth.get_user(uid)
    if not ex:
        raise HTTPException(404, "Benutzer nicht gefunden")
    if ex["role"] == "admin" and not auth.admin_count(exclude=uid) and not auth.ENV_PASS:
        raise HTTPException(400, "Der letzte Admin kann nicht gelöscht werden")
    if ex["id"] == guard.user_of(request).get("id"):
        raise HTTPException(400, "Das eigene Konto kann nicht gelöscht werden")
    auth.delete_user(uid)
    return {"ok": True}


@router.get("/api/audit")
def audit_list(limit: int = 300):
    """Änderungsprotokoll, neueste Einträge zuerst."""
    return auth.list_audit(min(max(limit, 1), 5000))


@router.get("/api/audit/export")
def audit_export(request: Request, format: str = Query(pattern=logexport.FORMAT_RX), tz: str = Query("", max_length=64),
                 lang: str = Query("de", max_length=10)):
    """Ganzes Änderungsprotokoll als Datei (XML oder TXT). tz: Zeitzone des Browsers."""
    content = auth.export_audit(format, request.app.version, tz, i18n.known(lang))
    return logexport.response(content, "datencollector-aenderungen", format)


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
    """LDAP-Einstellungen prüfen und ein maskiertes Passwort durch das gespeicherte ersetzen.

    Bei geändertem Server geht das nicht: Sonst ließe sich das gespeicherte Passwort an einen fremden Server schicken."""
    d = l.model_dump()
    if d["bind_password"] == common.SECRET:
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
    """Stand der regelmäßigen Neuprüfung der Domänenbenutzer für die Oberfläche."""
    cfg = auth.ldap_settings()
    st = dict(adcheck.state)
    st["enabled"] = bool(cfg.get("enabled"))
    st["active"] = auth.recheck_active(cfg)
    st["no_service_account"] = bool(cfg.get("enabled") and not cfg.get("bind_user"))
    st["blocked_users"] = [u["username"] for u in auth.list_users() if u["source"] == "ad" and u.get("ad_block")]
    return st


@router.get("/api/auth/ldap")
def ldap_get():
    """LDAP-Einstellungen, Passwort maskiert."""
    d = auth.ldap_settings()
    d["bind_password"] = common.SECRET if d.get("bind_password") else ""
    d["recheck_state"] = _ldap_state()
    return d


@router.put("/api/auth/ldap")
def ldap_put(l: LdapIn):
    """LDAP-Einstellungen speichern und die Neuprüfung anstoßen."""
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


@router.post("/api/auth/ldap/recheck")
async def ldap_recheck():
    """Domänenbenutzer sofort neu prüfen (Konto, Gruppen, Rolle)."""
    await run_in_threadpool(adcheck.run_once)
    return _ldap_state()


# Domänen-Anmeldung mit einem Benutzer ausprobieren, ohne etwas zu speichern.
class LdapTest(BaseModel):
    settings: LdapIn
    username: str
    password: str


@router.post("/api/auth/ldap/test")
async def ldap_test(t: LdapTest):
    """Anmeldung an der Domäne probieren, ohne etwas zu speichern."""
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


@router.get("/api/web-access")
def web_access_get():
    """Einstellung für den Zugriff aus dem Netzwerk (nur Windows-Programm)."""
    return {**{"enabled": False, "port": 8090, "https": True}, **(store.get_setting("web_access", {}) or {}),
            "windows": sys.platform == "win32"}


@router.put("/api/web-access")
def web_access_put(w: WebAccess):
    """Netzwerkzugang einstellen. Wirkt erst nach einem Neustart, weil Port und HTTPS beim Start feststehen."""
    if w.enabled and not auth.auth_active():
        raise HTTPException(400, "Zuerst einen Admin-Benutzer anlegen – ohne Anmeldung wird kein Netzwerkzugang geöffnet")
    store.set_setting("web_access", w.model_dump())
    return {"ok": True, "restart": True}
