"""HTML-Seiten und Dateien, die unter einer festen Adresse im Wurzelpfad liegen.

Alles Übrige (CSS, JavaScript, Bilder) liefert StaticFiles unter /static aus. Die Dateien hier brauchen
trotzdem eine eigene Route, weil StaticFiles aus /login nicht login.html macht und der Service Worker im
Wurzelpfad liegen muss.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, RedirectResponse

from .. import api_v1
from . import system

STATIC = Path(__file__).resolve().parent.parent / "static"

router = APIRouter()

# Adresse, Datei, Name der Route (steht im OpenAPI-Schema)
PAGES = [
    ("/", "index.html", "index"),
    ("/login", "login.html", "login_page"),
    ("/einrichtung", "einrichtung.html", "setup_page"),
    ("/ansicht", "ansicht.html", "viewer_page"),
    ("/dashboard", "dashboard.html", "dashboard_page"),
]


def _serve(path: str, file: str, name: str, media_type: str | None = None, cache: str = "no-cache", in_schema: bool = False):
    """Route anlegen, die genau eine Datei ausliefert.

    "no-cache" heißt: Der Browser darf speichern, fragt aber jedes Mal nach, ob sich die Datei geändert hat.
    So ist nach einem Update sofort die neue Oberfläche da."""
    def send():
        return FileResponse(STATIC / file, media_type=media_type, headers={"Cache-Control": cache})
    router.add_api_route(path, send, methods=["GET"], name=name, include_in_schema=in_schema)


for _path, _file, _name in PAGES:
    _serve(_path, _file, _name, in_schema=True)
_serve("/api-docs", "apidocs.html", "api_docs_page")
_serve("/favicon.ico", "favicon.ico", "favicon", "image/x-icon", "public, max-age=86400")
_serve("/manifest.webmanifest", "manifest.webmanifest", "manifest", "application/manifest+json")
# Im Wurzelpfad, damit der Service Worker die ganze Oberfläche abdeckt (unter /static gälte er nur dort)
_serve("/sw.js", "sw.js", "service_worker", "text/javascript")


@router.get("/docs", include_in_schema=False)
def api_docs_redirect():
    """Übliche FastAPI-Adresse, führt auf die eigene Doku-Seite."""
    return RedirectResponse("/api-docs", status_code=307)


_OPENAPI_V1 = None   # wird beim ersten Abruf erzeugt und bleibt bis zum Neustart gültig


@router.get("/api/v1/openapi.json", include_in_schema=False)
def openapi_v1(request: Request):
    """OpenAPI-Schema nur der stabilen Endpunkte (/api/v1, /health, /metrics)."""
    global _OPENAPI_V1
    if _OPENAPI_V1 is None:
        routes = list(api_v1.router.routes) + [r for r in system.router.routes if r.path in ("/health", "/metrics")]
        spec = get_openapi(title="Datencollector API", version=request.app.version, routes=routes, description=api_v1.DESCRIPTION,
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
