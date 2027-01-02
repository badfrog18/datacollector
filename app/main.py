"""Startpunkt der WebUI und REST-API: baut die FastAPI-App aus den Modulen in app/web zusammen.

Die Endpunkte selbst stehen je Thema in app/web/*.py. Hier liegt nur, was die ganze App betrifft:
Start und Stopp der Hintergrunddienste, Fehlerbehandlung, Reihenfolge der Router, MCP und /static.
"""
from __future__ import annotations

import logging
import math
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route

from . import adcheck, api_v1, auth, backup, diag, eventlog, internal_db, migrate, remote_backup, report, retention, store, updates, usage
from .collector import browse_connection, check_variables, manager
from .plugins import REGISTRY, load_plugins
from .targets import TARGET_TYPES, targets
from .web import (accounts, backups, common, connections, dashboards, databases, dbquery, device_templates, diagnose, guard,
                  history, notifications, pages, reports, system, variables, views, watch)

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("datacollector")
diag.install_log_handler()
# Einzige Stelle für die Versionsnummer. Die GitHub Actions und der Android-Build lesen genau diese Zeile aus
# app/main.py, deshalb nicht verschieben. Die Module in app/web holen sie über request.app.version.
VERSION = "0.34.0"


@asynccontextmanager
async def lifespan(app):
    """Hintergrunddienste mit der App starten und beim Beenden wieder stoppen."""
    eventlog.LOG.start(VERSION)   # zuerst, damit auch Warnungen beim Start im Log stehen
    load_plugins()
    store.db()
    # InfluxDB aus Umgebungsvariablen anlegen, solange noch kein Ziel existiert
    if not store.list_targets() and os.environ.get("INFLUX_URL"):
        store.create_target({"name": "InfluxDB", "type": "influxdb", "enabled": True,
                             "params": {k: os.environ.get(f"INFLUX_{k.upper()}", "") for k in ("url", "token", "org", "bucket")}})
    internal_db.seed()   # Neuinstallation: interne Datenbank als Ziel vorschlagen
    # Erst die Ziele, dann die Verbindungen: sonst gäbe es für die ersten Werte noch kein Ziel
    targets.reload()
    manager.start_all()
    watch.monitor.start()
    store.secure_files()
    auth.sync_env_admin()
    auth.announce_setup()
    updates.start(VERSION)
    backup.start(VERSION)
    remote_backup.start()
    retention.start()
    migrate.start_service()   # eine unterbrochene Übernahme alter Werte läuft weiter
    usage.start()
    report.start(VERSION)
    adcheck.start()
    log.info("Datencollector %s gestartet", VERSION)
    yield
    backup.stop()
    remote_backup.stop()
    retention.stop()
    migrate.stop_service()
    usage.stop()
    report.stop()
    adcheck.stop()
    # Umgekehrt zum Start: erst das Lesen beenden, dann die Ziele, damit die letzten Werte noch geschrieben werden
    manager.stop_all()
    targets.stop_all()
    eventlog.LOG.stop()


app = FastAPI(title="Datencollector", version=VERSION, lifespan=lifespan, docs_url=None, redoc_url=None)
app.middleware("http")(guard.auth_mw)   # Anmeldung, Rechte und Sicherheits-Header für jede Anfrage
app.add_middleware(guard.BodyLimit)     # zuletzt = ganz außen: begrenzt, was die anderen Schichten lesen können


def _json_safe(x):
    """NaN/±unendlich als Text, damit die Fehlermeldung selbst gültiges JSON bleibt."""
    if isinstance(x, float) and not math.isfinite(x):
        return str(x)
    if isinstance(x, dict):
        return {k: _json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_json_safe(v) for v in x]
    return x


def _short(x) -> bool:
    """Einzelner kurzer Wert, der in die Fehlermeldung darf?"""
    return isinstance(x, (bool, float)) or isinstance(x, int) and x.bit_length() < 64 or isinstance(x, str) and len(x) <= 200


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    """Ungültige Eingaben als 422 melden."""
    # Standard-Handler gibt die abgelehnte Eingabe zurück; bei NaN/Infinity scheitert dessen JSON -> HTTP 500
    # Große Eingaben nicht zurückgeben: Kopieren und Ausgeben kostete ein Mehrfaches der Anfrage an Speicher
    errs = [{**{k: v for k, v in e.items() if k != "input"}, **({"input": e["input"]} if _short(e.get("input")) else {})}
            for e in list(exc.errors())[:50]]
    return JSONResponse(status_code=422, content={"detail": _json_safe(jsonable_encoder(errs))})


# ---------- Endpunkte ----------
# Neue Endpunkte auch in die Rechte-Listen in app/web/guard.py eintragen.
for _m in (accounts, system, connections, diagnose, device_templates, variables, databases, history, views, dashboards,
           reports, notifications, backups):
    app.include_router(_m.router)

# api_v1 und mcp_server bekommen ihre Abhängigkeiten übergeben statt sie zu importieren (vermeidet Zirkelimporte)
api_v1.bind(manager=manager, history=dbquery.history, stored_fields=dbquery.stored_fields, extremes=dbquery.extremes,
            consumption=dbquery.consumption, unit_of=dbquery.unit_of, target_types=TARGET_TYPES, version=VERSION,
            alarm_feed=watch.alarm_feed, targets_diag=targets.diagnostics)
app.include_router(api_v1.router)
try:   # MCP-Server (/mcp); fehlt das Paket, läuft der Rest trotzdem
    from . import mcp_server
    mcp_server.bind(version=VERSION, manager=manager, targets_diag=targets.diagnostics, alarm_snapshot=watch.monitor.alarm_snapshot,
                    registry=REGISTRY, mask=common.mask_conn, clean=common.clean_params, ConnectionIn=connections.ConnectionIn,
                    VariableIn=variables.VariableIn, create_conn=connections.create_conn, update_conn=connections.update_conn,
                    sql_guard=common.sql_guard, check_var=variables.check_var, var_data=variables.var_data,
                    browse=browse_connection, check_variables=check_variables, save_dashboard=dashboards.save_dashboard,
                    history_targets=dbquery.history_target_ids, notifications=notifications)
    _mcp_app = mcp_server.app
except Exception as _e:  # noqa: BLE001
    log.error("MCP-Server nicht verfügbar: %s", _e)

    class _NoMcp:
        """Ersatz, der auf /mcp verständlich mit 503 antwortet."""
        async def __call__(self, scope, receive, send):
            """Jede Anfrage mit 503 beantworten."""
            await JSONResponse({"detail": "MCP-Server nicht verfügbar"}, status_code=503)(scope, receive, send)
    _mcp_app = _NoMcp()
# Als Starlette-Route mit ASGI-Objekt: Mit einer Funktion als Endpunkt wäre nur GET erlaubt
app.router.routes.append(Route("/mcp", endpoint=_mcp_app))
app.mount("/static", StaticFiles(directory=pages.STATIC), name="static")
app.include_router(pages.router)
