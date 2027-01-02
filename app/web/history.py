"""Verlauf und Verbrauch für den Reiter Verlauf der Oberfläche. Die Abfragen selbst stehen in dbquery.py."""
from __future__ import annotations


from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field as PField

from .. import meter as meter_mod, store
from ..collector import gap_s
from ..targets import TARGET_TYPES
from . import dbquery, fastjson

router = APIRouter()


@router.get("/api/history/series")
def history_series():
    """Auswählbare Variablen je Verbindung (aus der Konfiguration)."""
    out = []
    for c in store.list_connections():
        out.append({"connection": c["name"], "folder": c["folder"], "measurement": c.get("measurement") or c["name"],
                    "targets": c.get("targets") or [],
                    "variables": [{"name": v["name"], "measurement": v.get("measurement") or c.get("measurement") or c["name"],
                                   "unit": dbquery.unit_of(v), "gap_s": gap_s(c, v),
                                   **({"meter": {"kind": v["meter"].get("kind"), "unit": dbquery.unit_of(v),
                                                 "stichtag": v["meter"].get("stichtag")}}
                                      if meter_mod.active(v.get("meter")) else {})}
                                  for v in store.list_variables(c["id"])]})
    return {"connections": out,
            "targets": [{"id": t["id"], "name": t["name"], "type": t["type"], "steps": dbquery.steps(t)} for t in store.list_targets()
                        if TARGET_TYPES.get(t["type"]) and TARGET_TYPES[t["type"]].supports_history]}


class HistoryQuery(BaseModel):
    target: int
    connection: str
    measurement: str
    fields: list[str] = PField(max_length=50)
    start: float = PField(allow_inf_nan=False)  # Unix-Sekunden
    end: float = PField(allow_inf_nan=False)
    points: int = PField(800, ge=50, le=5000)


class ConsumptionQuery(BaseModel):
    target: int
    connection: str
    measurement: str
    fields: list[str] = PField(max_length=8)
    start: float = PField(allow_inf_nan=False)
    end: float = PField(allow_inf_nan=False)
    period: str = "tag"


@router.post("/api/history/consumption")
async def history_consumption(q: ConsumptionQuery):
    """Verbrauch je Zeitraum für die Balkenansicht."""
    return {"bars": await dbquery.consumption(q.target, q.connection, q.measurement, q.fields, q.start, q.end, q.period)}


@router.post("/api/history")
async def history(q: HistoryQuery, request: Request):
    """Verlauf der gewählten Variablen."""
    data, bucket = await dbquery.history(q.target, q.connection, q.measurement, q.fields, q.start, q.end, q.points)
    return await run_in_threadpool(fastjson.respond, request, {"series": data, "bucket_s": bucket})
