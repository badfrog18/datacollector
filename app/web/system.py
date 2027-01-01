"""Zustand und Verwaltung des Collectors: /health, /metrics, Überwachungszugang, API-Tokens, Updates."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field as PField

from .. import apitokens, auth, diag, health as health_mod, licenses, updates
from ..collector import manager
from ..targets import targets
from . import guard

router = APIRouter()


# ---------- Zustand und Überwachung ----------
def _monitor_access(request: Request) -> bool:
    """Details von /health und /metrics: Einstellung "offen", gültiges Bearer-Token oder angemeldet (Admin/Bearbeiter)."""
    if health_mod.settings()["access"] == "open":
        return True
    token = health_mod.bearer(request.headers.get("authorization", ""))
    if apitokens.looks_like(token):    # API-Token eines Admins/Bearbeiters gilt auch hier
        u = guard.token_user(request)
        return bool(u) and u["role"] in ("admin", "bearbeiter")
    if token:
        key = f"monitor:{guard.client_ip(request)}"
        if auth.locked(key):
            return False
        if health_mod.token_ok(token):
            auth.cleared(key)
            return True
        auth.failed(key)
        return False
    u = guard.current_user(request)
    return bool(u) and u["role"] in ("admin", "bearbeiter")


def _health_data(version: str):
    """Rohdaten für /health und /metrics."""
    conns, tgts = manager.diagnostics(), targets.diagnostics()
    return conns, tgts, diag.system_info(version)


@router.get("/health")
def health(request: Request, details: bool = False):
    """Für Docker-HEALTHCHECK, Unraid, Uptime Kuma: 200 bei ok/degraded, 503 bei fail.
    Ohne Zugriffsrecht nur der Gesamtzustand; mit ?details=1 zusätzlich je Verbindung/Datenbank."""
    conns, tgts, system = _health_data(request.app.version)
    h = health_mod.evaluate(conns, tgts, system)
    out = {"ok": h["status"] != "fail", "status": h["status"]}
    if details:
        if not _monitor_access(request):
            return JSONResponse({"detail": "Details nur mit Token (Authorization: Bearer …) oder freigegebenem Zugriff"},
                                status_code=401, headers={"WWW-Authenticate": "Bearer"})
        out.update(version=request.app.version, uptime_s=system.get("uptime_s"), reasons=h["reasons"], components=h["components"])
    return JSONResponse(out, status_code=503 if h["status"] == "fail" else 200)


@router.get("/metrics")
def metrics(request: Request):
    """Prometheus-Textformat (Version 0.0.4)."""
    if not _monitor_access(request):
        return Response("Unauthorized: Authorization: Bearer <Token> nötig\n", status_code=401, media_type="text/plain",
                        headers={"WWW-Authenticate": "Bearer"})
    conns, tgts, system = _health_data(request.app.version)
    return Response(health_mod.metrics(request.app.version, conns, tgts, system), media_type="text/plain; version=0.0.4; charset=utf-8")


class MonitoringIn(BaseModel):
    access: str = PField("token", pattern="^(token|open)$")


@router.get("/api/monitoring")
def monitoring_get():
    """Einstellung für den Zugriff auf /health-Details und /metrics."""
    return health_mod.public_settings()


@router.put("/api/monitoring")
def monitoring_put(m: MonitoringIn):
    """Zugriff festlegen: mit Token oder offen."""
    health_mod.set_access(m.access)
    return health_mod.public_settings()


@router.post("/api/monitoring/token")
def monitoring_token():
    """Neues Token; wird nur in dieser Antwort im Klartext geliefert."""
    return {"token": health_mod.new_token(), **health_mod.public_settings()}


@router.delete("/api/monitoring/token")
def monitoring_token_delete():
    """Überwachungs-Token löschen."""
    health_mod.delete_token()
    return health_mod.public_settings()


# ---------- API-Tokens (Admin) ----------
class TokenIn(BaseModel):
    name: str = PField(min_length=1, max_length=80)
    user_id: int
    scope: str = PField("read", pattern="^(read|write)$")
    days: int | None = PField(None, ge=1, le=apitokens.MAX_DAYS)


@router.get("/api/tokens")
def tokens_list():
    """API-Tokens (ohne Klartext) und Benutzer für die Auswahl."""
    return {"tokens": apitokens.list_tokens(),
            "users": [{"id": u["id"], "username": u["username"], "role": u["role"], "enabled": u["enabled"]}
                      for u in auth.list_users()]}


@router.post("/api/tokens")
def tokens_create(t: TokenIn):
    """Neues Token; der Klartext steht nur in dieser Antwort."""
    try:
        token, entry = apitokens.create(t.user_id, t.name, t.scope, t.days)
    except apitokens.TokenError as e:
        raise HTTPException(400, str(e))
    return {"token": token, **entry}


@router.delete("/api/tokens/{tid}")
def tokens_delete(tid: int):
    """API-Token widerrufen."""
    if not apitokens.revoke(tid):
        raise HTTPException(404, "Token nicht gefunden")
    return {"ok": True}


# ---------- Updates ----------
@router.get("/api/changelog")
def api_changelog():
    """Versionshinweise für das Info-Fenster."""
    return updates.changelog()


@router.get("/api/licenses", response_class=PlainTextResponse)
def api_licenses():
    """Lizenztexte aller enthaltenen Bibliotheken als Text."""
    return licenses.text()


@router.get("/api/update")
def api_update():
    """Letztes bekanntes Ergebnis der Update-Suche."""
    return updates.state()


@router.post("/api/update/check")
async def api_update_check():
    """Jetzt nach Updates suchen."""
    return await run_in_threadpool(updates.check)


class UpdateSettings(BaseModel):
    enabled: bool


@router.put("/api/update/settings")
def api_update_settings(s: UpdateSettings):
    """Automatische Update-Suche ein- oder ausschalten."""
    updates.set_enabled(s.enabled)
    return updates.state()


@router.post("/api/update/install")
def api_update_install():
    """Update mit einem Klick (nur Windows-Programm). Läuft im Hintergrund weiter."""
    try:
        updates.install(str(Path(os.environ.get("COLLECTOR_DB", "/data/collector.db")).absolute().parent))
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return updates.state()
