"""Voreingestellte Ansichten: gespeicherte Verläufe, auch für Betrachter unter /ansicht."""
from __future__ import annotations


from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field as PField

from .. import auth, meter as meter_mod, store
from ..collector import gap_s
from . import dbquery, fastjson, guard

router = APIRouter()

MAX_VIEWS = 1000


class ViewItem(BaseModel):
    c: str = PField(max_length=500)   # Verbindung
    m: str = PField(max_length=500)   # Measurement
    f: str = PField(max_length=1000)  # Variable (Feld)


class ViewIn(BaseModel):
    name: str = PField(max_length=200)
    target: int
    items: list[ViewItem] = PField(min_length=1, max_length=8)
    range_s: int = PField(86400, ge=60, le=10 * 366 * 86400)
    split: bool = True
    shared: bool = True
    period: str = PField("", pattern=r"^(|stunde|tag|woche|monat|jahr)$")   # leer = Verlauf, sonst Verbrauch je Zeitraum


@router.get("/api/views")
def views_list(request: Request):
    """Ansichten, die der Benutzer sehen darf."""
    tn = {t["id"]: t["name"] for t in store.list_targets()}
    return [{**v, "target_name": tn.get(v["target"], "?")} for v in auth.views_for(guard.user_of(request))]


def _check_view(v: ViewIn, vid=None):
    """Name (eindeutig) und Datenbank prüfen."""
    if not v.name.strip():
        raise HTTPException(400, "Name eingeben")
    if not store.get_target(v.target):
        raise HTTPException(400, "Datenbank nicht gefunden")
    views = auth.list_views()
    if vid is None and len(views) >= MAX_VIEWS:   # jeder Aufruf der Seite lädt alle
        raise HTTPException(400, f"Höchstens {MAX_VIEWS} Ansichten")
    for x in views:
        if x["name"].lower() == v.name.strip().lower() and x["id"] != vid:
            raise HTTPException(400, "Eine Ansicht mit diesem Namen gibt es schon")


@router.post("/api/views")
def views_create(v: ViewIn):
    """Ansicht anlegen."""
    _check_view(v)
    return {"id": auth.save_view(v.model_dump())}


@router.put("/api/views/{vid}")
def views_update(vid: int, v: ViewIn):
    """Ansicht ändern."""
    if not auth.get_view(vid):
        raise HTTPException(404, "Ansicht nicht gefunden")
    _check_view(v, vid)
    auth.save_view(v.model_dump(), vid)
    return {"ok": True}


@router.delete("/api/views/{vid}")
def views_delete(vid: int):
    """Ansicht löschen und aus den Freigaben der Benutzer entfernen."""
    auth.delete_view(vid)
    for u in auth.list_users():
        if vid in u["views"]:
            auth.update_user(u["id"], {"views": [x for x in u["views"] if x != vid]})
    return {"ok": True}


def _meter_pub(connection, field):
    """Zählerart und Einheit für die Anzeige, leer wenn kein Zähler."""
    v = dbquery.var_cfg(connection, field) or {}
    m = v.get("meter") or {}
    return {"kind": m.get("kind"), "unit": dbquery.unit_of(v)} if meter_mod.active(m) else {}


# Betrachter dürfen nur den Zeitraum wählen, nicht die Variablen.
class ViewRange(BaseModel):
    start: float = PField(allow_inf_nan=False)
    end: float = PField(allow_inf_nan=False)
    points: int = PField(800, ge=50, le=5000)


@router.post("/api/views/{vid}/history")
async def views_history(vid: int, r: ViewRange, request: Request):
    """Daten einer Ansicht. Betrachter dürfen nur das abfragen, was die Ansicht enthält, nur der Zeitraum ist frei.

    Je Verbindung und Measurement läuft eine Abfrage für alle Felder zusammen."""
    v = next((x for x in auth.views_for(guard.user_of(request)) if x["id"] == vid), None)
    if not v:
        raise HTTPException(404, "Ansicht nicht gefunden oder nicht freigegeben")
    try:
        return await _view_data(v, r, request)
    except HTTPException as e:
        if guard.user_of(request)["role"] == "betrachter":
            raise HTTPException(e.status_code, dbquery.viewer_text(str(e.detail)), e.headers) from None
        raise


async def _view_data(v: dict, r: ViewRange, request: Request):
    """Daten einer Ansicht abfragen (Rechte sind geprüft)."""
    groups = {}
    for i, it in enumerate(v["items"]):
        groups.setdefault((it["c"], it["m"]), []).append((i, it["f"]))
    if v.get("period"):
        bars = {}
        for (c, m), lst in groups.items():
            data = await dbquery.consumption(v["target"], c, m, [f for _, f in lst], r.start, r.end, v["period"])
            for i, f in lst:
                bars[str(i)] = data.get(f, [])
        return {"bars": bars, "meters": {str(i): _meter_pub(it["c"], it["f"]) for i, it in enumerate(v["items"])}}
    out, bucket = {}, 1
    for (c, m), lst in groups.items():
        data, bucket = await dbquery.history(v["target"], c, m, [f for _, f in lst], r.start, r.end, r.points)
        for i, f in lst:
            out[str(i)] = data.get(f, [])
    conns = {c["name"]: c for c in store.list_connections()}
    gaps = {}
    for i, it in enumerate(v["items"]):
        var = dbquery.var_cfg(it["c"], it["f"])
        gaps[str(i)] = gap_s(conns[it["c"]], var) if var else None
    units = {str(i): dbquery.unit_of(dbquery.var_cfg(it["c"], it["f"])) for i, it in enumerate(v["items"])}
    return await run_in_threadpool(fastjson.respond, request, {"series": out, "bucket_s": bucket, "units": units, "gaps": gaps,
                                                               "steps": dbquery.steps(store.get_target(v["target"]))})
