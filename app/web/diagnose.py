"""Verbindungstest in Stufen und Daten der Diagnose-Seite."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field as PField

from .. import auth, diag, eventlog, i18n, logexport, secretutil, store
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


_KIND = Query("", pattern="^(|verbindung|datenbank|programm)$")
_SOURCE = Query(None, ge=0, le=2**63 - 1)
_LEVEL = Query("", pattern="^(|error|warn|info)$")
_SEARCH = Query("", max_length=200)


@router.get("/api/log")
def log_entries(kind: str = _KIND, source_id: int | None = _SOURCE, level: str = _LEVEL, q: str = _SEARCH,
                active: bool = False, limit: int = Query(100, ge=1, le=1000)):
    """Dauerhaftes Log der Fehler und Warnungen für die Diagnose-Seite, neueste zuerst."""
    return {**eventlog.LOG.query(kind=kind, source_id=source_id, level=level, q=q, active=active, limit=limit),
            "keep_days": eventlog.keep()["days"]}


def _keep_field(key: str):
    """Ganzzahl im erlaubten Bereich der Aufbewahrung."""
    lo, hi = eventlog.KEEP_RANGE[key]
    return PField(eventlog.KEEP_DEFAULT[key], ge=lo, le=hi)


class LogKeep(BaseModel):
    days: int = _keep_field("days")
    max_entries: int = _keep_field("max_entries")
    audit_days: int = _keep_field("audit_days")
    audit_max: int = _keep_field("audit_max")


@router.get("/api/log/settings")
def get_log_settings():
    """Aufbewahrung des Logs und des Änderungsprotokolls."""
    return eventlog.keep()


@router.put("/api/log/settings")
def put_log_settings(k: LogKeep):
    """Aufbewahrung ändern (Admin). Was darüber hinausgeht, wird sofort gelöscht. Nicht genannte Felder bleiben."""
    store.set_setting("log_keep", {**eventlog.keep(), **k.model_dump(exclude_unset=True)})
    eventlog.LOG.prune()
    auth.prune_audit()
    return eventlog.keep()


@router.get("/api/log/export")
def log_export(request: Request, format: str = Query(pattern=logexport.FORMAT_RX), kind: str = _KIND, source_id: int | None = _SOURCE,
               level: str = _LEVEL, q: str = _SEARCH, active: bool = False, tz: str = Query("", max_length=64),
               lang: str = Query("de", max_length=10)):
    """Log als Datei (XML oder TXT), gleiche Filter wie /api/log, aber alle Treffer. tz: Zeitzone des Browsers."""
    r = eventlog.LOG.query(kind=kind, source_id=source_id, level=level, q=q, active=active,
                           limit=len(eventlog.KINDS) * eventlog.KEEP_RANGE["max_entries"][1])
    version = request.app.version
    content = eventlog.to_xml(r, version, tz) if format == "xml" else eventlog.to_txt(r, version, tz, i18n.known(lang))
    return logexport.response(content, "datencollector-log", format)
