"""Regelmäßige Neuprüfung der Domänenbenutzer (Active Directory/LDAP).

Ohne Neuprüfung behält ein in der Domäne gesperrter oder aus der Gruppe entfernter Benutzer seine
Sitzung (gleitend) und seine API-Tokens. Diese Prüfung läuft alle `recheck_min` Minuten mit dem
Dienstkonto und prüft jeden Domänenbenutzer, der eine Sitzung oder ein API-Token hat:

- Konto nicht mehr vorhanden, deaktiviert oder abgelaufen, oder in keiner passenden Gruppe mehr
  -> Zugang gesperrt (`users.ad_block`), Sitzungen beendet, Tokens gelten nicht mehr. Kommt das Konto
  in der Domäne zurück, gibt die nächste Prüfung bzw. Anmeldung den Zugang wieder frei.
- Rolle aus den Gruppen geändert -> Rolle übernehmen (gilt sofort für Sitzung und Tokens).
- Passwort in der Domäne nach Sitzungsbeginn geändert oder zurückgesetzt („muss Kennwort ändern“,
  pwdLastSet = 0) -> Sitzungen beenden (Tokens bleiben).
- Domäne nicht erreichbar -> nichts ändern; nach `offline_grace_h` Stunden ohne erfolgreiche Prüfung
  lässt auth.ad_denied() Sitzungen und Tokens nicht mehr zu (lokale Benutzer und der Notfall-Admin
  sind davon nicht betroffen).

Alles Wichtige steht im Änderungsprotokoll (Benutzer „Domäne“).
"""
from __future__ import annotations

import logging
import threading
import time

from . import auth, store

log = logging.getLogger("datacollector.adcheck")
WHO = "Domäne"
TICK_S = 30

state = {"last_run": None, "ok": None, "error": "", "checked": 0, "blocked": 0, "unreachable_since": None}
_run_lock = threading.Lock()
_kick = threading.Event()
_stop = threading.Event()
_thread: threading.Thread | None = None


def _candidates() -> list[dict]:
    """Aktive Domänenbenutzer mit gültiger Sitzung oder API-Token (andere werden bei der Anmeldung geprüft)."""
    now = time.time()
    with store._lock:
        ids = {r[0] for r in store.db().execute(
            "SELECT user_id FROM sessions WHERE expires>=? UNION "
            "SELECT user_id FROM api_tokens WHERE expires IS NULL OR expires>=?", (now, now))}
    return [u for u in auth.list_users() if u["source"] == "ad" and u["enabled"] and u["id"] in ids]


def _tokens_of(uid) -> int:
    """Anzahl der API-Tokens eines Benutzers, nur für den Text im Änderungsprotokoll."""
    with store._lock:
        return store.db().execute("SELECT COUNT(*) FROM api_tokens WHERE user_id=?", (uid,)).fetchone()[0]


def _block(u, reason):
    """Zugang sperren und Sitzungen beenden. True nur beim ersten Mal, damit dieselbe Sperre nicht jede Runde
    neu im Änderungsprotokoll steht."""
    n = auth.end_sessions(u["id"])
    if u.get("ad_block") == reason:
        return False
    auth.update_user(u["id"], {"ad_block": reason})
    auth.audit(WHO, "Zugang gesperrt", f"{u['username']}: {reason} ({n} Sitzung(en) beendet, "
                                        f"{_tokens_of(u['id'])} API-Token(s) gesperrt)")
    log.warning("Domänenbenutzer %s gesperrt: %s", u["username"], reason)
    return True


def _check_user(conn, cfg, u, resolved, now):
    """Einen Benutzer mit dem Stand in der Domäne abgleichen: sperren, freigeben, Rolle und Anzeigename
    übernehmen. True = in dieser Runde neu gesperrt. resolved merkt sich die Gruppen-DNs für die ganze
    Runde."""
    info = auth.ldap_lookup(conn, cfg, u["username"], resolved, login=u.get("ad_login"))
    if info is None:
        return _block(u, "Domänenkonto nicht mehr vorhanden")
    auth.check_identity(u["id"], u["username"], info.get("guid", ""))
    if info["disabled"]:
        return _block(u, "Domänenkonto deaktiviert")
    if info["expired"]:
        return _block(u, "Domänenkonto abgelaufen")
    if info["role"] is None:
        return _block(u, "in keiner der eingetragenen Gruppen mehr")
    upd = {"ad_checked": now}
    if u.get("ad_block"):
        upd["ad_block"] = ""
        auth.audit(WHO, "Zugang wieder freigegeben", u["username"])
    if info["role"] != u["role"]:
        upd["role"] = info["role"]
        auth.audit(WHO, "Rolle aus Gruppen geändert",
                   f"{u['username']}: {auth.ROLE_LABEL.get(u['role'], u['role'])} → {auth.ROLE_LABEL[info['role']]}")
    if info["display"] and info["display"] != u.get("display"):
        upd["display"] = info["display"]
    auth.update_user(u["id"], upd)
    pls = info.get("pwd_last_set")
    if info.get("pwd_must_change"):
        n = auth.end_sessions(u["id"])
        if n:
            auth.audit(WHO, "Sitzungen beendet", f"{u['username']}: Kennwort muss in der Domäne geändert werden ({n})")
    elif pls:
        n = auth.end_sessions(u["id"], before=pls)
        if n:
            auth.audit(WHO, "Sitzungen beendet", f"{u['username']}: Passwort in der Domäne geändert ({n})")
    return False


def _expire_after_grace(cfg):
    """Domäne zu lange nicht erreichbar: Sitzungen der betroffenen Benutzer beenden (einmal protokollieren)."""
    for u in _candidates():
        if auth.ad_denied(u, cfg) and auth.end_sessions(u["id"]):
            auth.audit(WHO, "Sitzungen beendet", f"{u['username']}: Domäne länger als die Kulanzzeit nicht erreichbar")


def run_once() -> dict:
    """Eine Prüfrunde (auch per „Jetzt prüfen“). Gibt den Zustand zurück."""
    with _run_lock:
        cfg = auth.ldap_settings()
        now = time.time()
        state["last_run"] = now
        if not auth.recheck_active(cfg):
            state.update(ok=None, error="", checked=0, blocked=0, unreachable_since=None)
            return dict(state)
        users = _candidates()
        checked = blocked = 0
        err = ""
        conn = None
        try:
            if users:
                conn = auth.ldap_service_conn(cfg)
                resolved = {}
                for u in users:
                    if _check_user(conn, cfg, u, resolved, now):
                        blocked += 1
                    checked += 1
        except auth.LoginError as e:
            err = str(e)
        except Exception as e:   # Netz-/Protokollfehler von ldap3
            err = f"{type(e).__name__}: {e}"
        finally:
            if conn is not None:
                try:
                    conn.unbind()
                except Exception:
                    pass
        if err:
            if not state.get("unreachable_since"):
                state["unreachable_since"] = now
                auth.audit(WHO, "Neuprüfung fehlgeschlagen", f"{err[:300]} – Zugang bleibt höchstens "
                                                             f"{cfg.get('offline_grace_h')} h ab der letzten erfolgreichen Prüfung")
                log.warning("Neuprüfung der Domänenbenutzer fehlgeschlagen: %s", err)
            _expire_after_grace(cfg)
        elif state.get("unreachable_since"):
            auth.audit(WHO, "Neuprüfung wieder erfolgreich", f"{checked} Benutzer geprüft")
            state["unreachable_since"] = None
        state.update(ok=not err, error=err, checked=checked, blocked=blocked)
        return dict(state)


def kick():
    """Nächste Runde sofort (z. B. nach dem Speichern der Einstellungen)."""
    _kick.set()


def _loop():
    """Prüf-Thread: läuft alle TICK_S Sekunden an, prüft aber nur, wenn recheck_min abgelaufen ist oder
    kick() kam."""
    while not _stop.is_set():
        try:
            cfg = auth.ldap_settings()
            due = auth.recheck_active(cfg) and (
                not state["last_run"] or time.time() - state["last_run"] >= int(cfg.get("recheck_min") or 15) * 60)
            if due or _kick.is_set():
                _kick.clear()
                run_once()
        except Exception:
            log.exception("Neuprüfung der Domänenbenutzer")
        _kick.wait(TICK_S)


def start():
    """Prüf-Thread starten (mehrfacher Aufruf schadet nicht)."""
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="adcheck", daemon=True)
    _thread.start()


def stop():
    """Prüf-Thread beenden. _kick weckt ihn aus der Wartezeit, sonst käme das Ende bis zu TICK_S später."""
    _stop.set()
    _kick.set()
