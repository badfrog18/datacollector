"""Verbindungstest in Stufen und Daten der Diagnose-Seite."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from .. import diag, eventlog, secretutil, store
from ..collector import manager
from ..plugins import REGISTRY
from ..targets import targets
from . import common

router = APIRouter()


# Verbindung, die getestet werden soll; darf auch noch ungespeichert sein.
class DiagIn(BaseModel):
    type: str = ""
    params: dict[str, Any] | None = None


@router.post("/api/connections/{cid}/diagnose")
async def diagnose_conn(cid: int, request: Request, d: DiagIn | None = None):
    """Verbindungstest in Stufen (DNS, Ping, Port, Protokoll, Testwert). Optional mit ungespeicherten Parametern
    aus dem Formular; maskierte Passwörter kommen aus der gespeicherten Verbindung."""
    c = common.conn_or_404(cid)
    if d is not None and d.params is not None:
        common.sql_guard(request, c["type"])
        c = {**c, "params": common.merge_secrets(common.clean_params(d.params), c["params"])}
    return await run_in_threadpool(diag.run_test, c, store.list_variables(cid), cid in manager.workers)


@router.post("/api/connections/diagnose")
async def diagnose_new(d: DiagIn, request: Request):
    """Test einer noch nicht gespeicherten Verbindung (nur Netzwerk und Protokoll, ohne Variablen)."""
    if d.type not in REGISTRY:
        raise HTTPException(400, f"Unbekannter Verbindungstyp {d.type}")
    common.sql_guard(request, d.type)
    if secretutil.has_masked(d.params):
        raise HTTPException(400, "Bitte Passwort/Token neu eingeben")
    return await run_in_threadpool(diag.run_test, {"type": d.type, "params": common.clean_params(d.params or {})}, [])


@router.get("/api/diagnostics")
def diagnostics(request: Request):
    """Daten der Diagnose-Seite: Verbindungen, Datenbanken (Schreibrate, Puffer), letzte Meldungen, System."""
    return {"system": diag.system_info(request.app.version), "connections": manager.diagnostics(),
            "targets": targets.diagnostics(), "log": diag.LOG.items()[-100:]}


@router.get("/api/log")
def log_entries(kind: str = Query("", pattern="^(|verbindung|datenbank|programm)$"), source_id: int | None = Query(None, ge=0, le=2**63 - 1),
                level: str = Query("", pattern="^(|error|warn|info)$"), q: str = Query("", max_length=200),
                active: bool = False, limit: int = Query(100, ge=1, le=1000)):
    """Dauerhaftes Log der Fehler und Warnungen für die Diagnose-Seite, neueste zuerst."""
    return {**eventlog.LOG.query(kind=kind, source_id=source_id, level=level, q=q, active=active, limit=limit),
            "keep_days": eventlog.KEEP_DAYS}
