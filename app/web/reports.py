"""Verbrauchsberichte als PDF oder CSV: verwalten, herunterladen, sofort senden. Den Zeitplan führt app/report.py aus."""
from __future__ import annotations

import time
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field as PField

from .. import i18n, notify, report as report_mod, store
from ..targets import TARGET_TYPES
from . import dbquery

router = APIRouter()


class ReportIn(BaseModel):
    id: str = PField("", max_length=20)
    name: str = PField(max_length=100)
    enabled: bool = True
    target: int
    items: list[int] = PField(min_length=1, max_length=report_mod.MAX_ITEMS)
    kind: str = PField("monat", pattern=r"^(tag|woche|monat|jahr)$")
    send: bool = False
    hour: int = PField(6, ge=0, le=23)
    formats: list[str] = PField(["pdf"], max_length=2)
    channels: list[str] = PField([], max_length=20)
    lang: str = PField("", max_length=10)


def _report_clean(d: dict) -> dict:
    """Bericht prüfen: Variablen, Datenbanken und Kanäle müssen vorhanden sein."""
    var_ids = {v["id"] for c in store.list_connections() for v in store.list_variables(c["id"])}
    tids = {t["id"] for t in store.list_targets() if TARGET_TYPES.get(t["type"]) and TARGET_TYPES[t["type"]].supports_history}
    chans = {str(c.get("id")) for c in notify.get_cfg()["channels"]}
    try:
        return report_mod.clean(d, var_ids, tids, chans, set(i18n.languages()))
    except ValueError as e:
        raise HTTPException(400, str(e))


def _report_next(rep: dict, st: dict, now: float) -> float | None:
    """Nächster geplanter Versand (Unix-Sekunden) oder None."""
    if not (rep.get("enabled") and rep.get("send")):
        return None
    t_send, a, _ = report_mod.send_time(rep, now)
    if st.get("sent") != report_mod.period_key(rep["kind"], a) and t_send >= float(st.get("armed") or 0):
        key = report_mod.period_key(rep["kind"], a)
        return max(t_send, float(st.get("retry_at") or 0) if st.get("fail_key") == key else 0)
    _, cur_end = report_mod.period(rep["kind"], datetime.fromtimestamp(now).date())
    return cur_end.timestamp() + rep["hour"] * 3600


@router.get("/api/reports")
def reports_list():
    """Alle Berichte mit letztem Ergebnis und nächstem Versand."""
    now = time.time()
    out = []
    for r in report_mod.get_reports():
        st = report_mod.state(r["id"])
        out.append({**r, "state": {k: st.get(k) for k in ("sent", "sent_at", "error", "error_at", "retry_at")},
                    "next": _report_next(r, st, now)})
    return {"reports": out, "max_items": report_mod.MAX_ITEMS,
            "channels": [{"id": c.get("id"), "name": c.get("name"), "type": c.get("type"), "enabled": c.get("enabled", True)}
                         for c in notify.get_cfg()["channels"]]}


@router.post("/api/reports")
def reports_save(r: ReportIn):
    """Bericht anlegen oder ändern."""
    rep = _report_clean(r.model_dump())
    try:
        report_mod.upsert(rep)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"id": rep["id"]}


@router.delete("/api/reports/{rid}")
def reports_delete(rid: str):
    """Bericht löschen."""
    report_mod.delete(rid)
    return {"ok": True}


class ReportRun(BaseModel):
    id: str = PField("", max_length=20)
    report: ReportIn | None = None      # ungespeicherter Bericht (Vorschau aus dem Dialog)
    date: str = PField("", pattern=r"^(\d{4}-\d{2}-\d{2})?$")   # ein Tag im gewünschten Zeitraum, leer = letzter abgeschlossener
    kind: str = PField("", pattern=r"^(|tag|woche|monat|jahr)$")
    format: str = PField("pdf", pattern=r"^(pdf|csv)$")
    lang: str = PField("", max_length=10)


def _report_for(q: ReportRun) -> tuple[dict, datetime, datetime]:
    """Bericht und Zeitraum (Beginn, Ende) zu einer Anfrage bestimmen."""
    if q.report is not None:
        rep = _report_clean(q.report.model_dump())
    else:
        rep = report_mod.get_report(q.id)
        if not rep:
            raise HTTPException(404, "Bericht nicht gefunden")
    if q.kind:
        rep = {**rep, "kind": q.kind}
    if q.date:
        try:
            d = datetime.strptime(q.date, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(400, "Ungültiges Datum")
        if not 2000 <= d.year <= 2100:
            raise HTTPException(400, "Ungültiges Datum")
        a, b = report_mod.period(rep["kind"], d)
    else:
        a, b = report_mod.last_completed(rep["kind"])
    return rep, a, b


@router.post("/api/reports/render")
async def reports_render(q: ReportRun, request: Request):
    """Bericht als PDF oder CSV herunterladen."""
    rep, a, b = _report_for(q)
    lang = q.lang if q.lang in i18n.languages() else report_mod.report_lang(rep)
    try:
        data = await dbquery.run_job(report_mod.build, rep, a, b)
        content = await run_in_threadpool(report_mod.render, data, q.format, lang, request.app.version)
    except report_mod.ReportError as e:
        raise HTTPException(400, str(e))
    name = report_mod.filename(data, q.format, lang)
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "_")
    from urllib.parse import quote as _quote
    return Response(content, media_type="application/pdf" if q.format == "pdf" else "text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{_quote(name)}"})


@router.post("/api/reports/{rid}/send")
async def reports_send(rid: str, request: Request, q: ReportRun | None = None):
    """Gespeicherten Bericht sofort senden, unabhängig vom Zeitplan."""
    q = q or ReportRun()
    q.id, q.report = rid, None
    rep, a, b = _report_for(q)
    try:
        res = await run_in_threadpool(report_mod.send, rep, a, b, request.app.version)
    except report_mod.ReportError as e:
        raise HTTPException(400, str(e))
    return {"result": res}
