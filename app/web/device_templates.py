"""Eigene Gerätevorlagen: aus einer Verbindung erzeugen, importieren, exportieren und anwenden."""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field as PField

from .. import devtemplates, secretutil, store
from . import common

router = APIRouter()


class TemplateFromConn(BaseModel):
    name: str = PField(..., max_length=devtemplates.NAME_MAX)
    description: str = PField("", max_length=devtemplates.DESC_MAX)
    ids: list[int] | None = None     # nur diese Variablen (leer = alle)


class TemplateMeta(BaseModel):
    name: str = PField(..., max_length=devtemplates.NAME_MAX)
    description: str = PField("", max_length=devtemplates.DESC_MAX)


def _tpl_or_404(tid: str) -> dict:
    """Vorlage laden oder mit 404 abbrechen."""
    t = devtemplates.get(tid)
    if not t:
        raise HTTPException(404, "Vorlage nicht gefunden")
    return t


def _tpl_file(t: dict) -> Response:
    """Vorlage als JSON-Datei zum Herunterladen."""
    name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in t["name"])[:60] or "vorlage"
    return Response(json.dumps(devtemplates.export(t), ensure_ascii=False, indent=1), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="vorlage_{name}.json"'})


@router.get("/api/device-templates")
def device_templates():
    """Eigene Vorlagen und die Namen der mitgelieferten."""
    from ..plugins import _modbus_templates as mt
    return {"items": devtemplates.list_templates(), "builtin": list(mt.TEMPLATES)}


@router.post("/api/connections/{cid}/device-template")
def save_device_template(cid: int, b: TemplateFromConn):
    """Variablen einer Verbindung als Vorlage speichern."""
    c = common.conn_or_404(cid)
    vs = store.device_variables(store.list_variables(cid))   # der Verbindungsstatus ist eine Option der Verbindung
    if b.ids:
        ids = set(b.ids)
        vs = [v for v in vs if v["id"] in ids]
    if not vs:
        raise HTTPException(400, "Keine Variablen für die Vorlage")
    # Vorlagen gibt man weiter: ohne Zugangsdaten, die in einer Adresse stehen
    vs = [{**v, "params": {k: secretutil.mask_text(x, "") for k, x in v["params"].items()}} for v in vs]
    try:
        return devtemplates.add(devtemplates.from_connection(c, vs, b.name, b.description))
    except devtemplates.TemplateError as e:
        raise HTTPException(400, str(e))


@router.post("/api/device-templates/import")
async def import_device_template(request: Request):
    """Vorlage aus einer JSON-Datei übernehmen."""
    raw = await request.body()
    try:
        tpl, notes = devtemplates.parse(raw)
        return {**devtemplates.add(tpl), "notes": notes}
    except devtemplates.TemplateError as e:
        raise HTTPException(400, str(e))


@router.get("/api/device-templates/builtin/export")
def export_builtin_template(name: str):
    """Mitgelieferte Modbus-Vorlage exportieren, z. B. als Ausgangspunkt für eine eigene."""
    try:
        return _tpl_file(devtemplates.from_builtin(name))
    except KeyError:
        raise HTTPException(404, "Vorlage nicht gefunden")


@router.get("/api/device-templates/{tid}/export")
def export_device_template(tid: str):
    """Eigene Vorlage exportieren."""
    return _tpl_file(_tpl_or_404(tid))


@router.put("/api/device-templates/{tid}")
def update_device_template(tid: str, b: TemplateMeta):
    """Angaben zur Vorlage ändern (nicht die Variablen)."""
    _tpl_or_404(tid)
    try:
        return devtemplates.update_meta(tid, b.name, b.description)
    except devtemplates.TemplateError as e:
        raise HTTPException(400, str(e))


@router.delete("/api/device-templates/{tid}")
def delete_device_template(tid: str):
    """Vorlage löschen. Bereits angelegte Variablen bleiben."""
    _tpl_or_404(tid)
    devtemplates.delete(tid)
    return {"ok": True}


@router.get("/api/connections/{cid}/device-templates/{tid}/items")
def device_template_items(cid: int, tid: str):
    """Variablen einer eigenen Vorlage zum Auswählen, Adressen passend zur Verbindung."""
    c = common.conn_or_404(cid)
    try:
        return {"ok": True, "items": devtemplates.items_for(_tpl_or_404(tid), c)}
    except devtemplates.TemplateError as e:
        raise HTTPException(400, str(e))
