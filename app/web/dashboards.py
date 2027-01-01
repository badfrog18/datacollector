"""Dashboards mit Kacheln: speichern, Bilder, Live-Werte und Daten aus der Datenbank.

/live kommt aus dem Speicher (häufig, billig), /spark aus der Datenbank (selten, teuer, mit Zwischenspeicher).
"""
from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field as PField

from .. import collector as collector_mod, dash_data, dash_images, dashboard as dash_mod, meter as meter_mod, store
from ..collector import manager
from ..targets import TARGET_TYPES
from . import dbquery, fastjson, guard, watch

router = APIRouter()


class DashboardIn(BaseModel):
    id: str = PField("", max_length=20)
    name: str = PField(max_length=100)
    shared: bool = True
    target: int | None = None
    tiles: list[dict[str, Any]] = PField([], max_length=dash_mod.MAX_TILES)


def _dash_or_404(did: str, request: Request):
    """Dashboard laden, wenn der Benutzer es sehen darf. Sonst ebenfalls 404, um seine Existenz nicht zu verraten."""
    d = next((x for x in dash_mod.visible(dash_mod.load(), guard.user_of(request)["role"]) if x["id"] == did), None)
    if not d:
        raise HTTPException(404, "Dashboard nicht gefunden oder nicht freigegeben")
    return d


@router.get("/api/dashboards")
def dashboards_list(request: Request):
    """Sichtbare Dashboards, für Admin und Bearbeiter mit wählbaren Datenbanken."""
    role = guard.user_of(request)["role"]
    edit = role in ("admin", "bearbeiter")
    items = dash_mod.visible(dash_mod.load(), role)
    out = {"items": items, "can_edit": edit,
           "max_tiles": dash_mod.MAX_TILES, "ranges": list(dash_mod.RANGES),
           "images": dash_images.metas(dash_mod.images_used(items))}
    if edit:
        out["targets"] = [{"id": t["id"], "name": t["name"]} for t in store.list_targets() if t["id"] in dbquery.history_target_ids()]
    return out


def save_dashboard(data: dict) -> dict:
    """Dashboard prüfen und speichern (Oberfläche und MCP). ValueError bei Fehlern."""
    known = set(dash_mod.var_index())
    old = {x["id"]: x for x in dash_mod.load()}.get(data.get("id"))
    # Kacheln, deren Variable inzwischen gelöscht/umbenannt wurde, dürfen beim Umsortieren bleiben
    keep = {cf for t in (old or {}).get("tiles", []) for cf in dash_mod.tile_vars(t)}
    clean = dash_mod.clean(data, dbquery.history_target_ids() | ({old["target"]} if old and old.get("target") else set()),
                           known | keep)
    old_imgs = {t.get("img") for t in (old or {}).get("tiles", [])}
    for t in clean["tiles"]:
        if t.get("img") and t["img"] not in old_imgs and dash_images.get(t["img"]) is None:
            raise ValueError("Anlagenbild nicht gefunden – bitte erneut hochladen")
    saved = dash_mod.upsert(clean)
    dash_images.gc(dash_mod.images_used())
    return saved


@router.post("/api/dashboards")
def dashboards_save(d: DashboardIn):
    """Dashboard aus der Oberfläche speichern."""
    try:
        return save_dashboard(d.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/api/dashboards/{did}")
def dashboards_delete(did: str):
    """Dashboard löschen, danach nicht mehr benutzte Bilder entfernen."""
    if not dash_mod.delete(did):
        raise HTTPException(404, "Dashboard nicht gefunden")
    dash_images.gc(dash_mod.images_used())
    return {"ok": True}


@router.post("/api/dashboards/images")
async def dashboards_image_upload(request: Request, filename: str = ""):
    """Bild für die Kachel „Anlagenbild“ (Rohdaten im Body). Prüft Typ, Größe und bei SVG den Inhalt."""
    if int(request.headers.get("content-length") or 0) > dash_images.MAX_BYTES:
        raise HTTPException(413, "Bild zu groß (höchstens 2 MB)")
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > dash_images.MAX_BYTES:
            raise HTTPException(413, "Bild zu groß (höchstens 2 MB)")

    def save():
        """Läuft im Threadpool, weil Prüfen und Speichern bei großen Bildern dauert."""
        dash_images.gc(dash_mod.images_used())   # Platz schaffen, bevor die Höchstzahl greift
        return dash_images.save(bytes(raw), filename[:100])
    try:
        return await run_in_threadpool(save)
    except dash_images.ImageError as e:
        raise HTTPException(400, str(e)) from None


@router.get("/api/dashboards/images/{iid}")
def dashboards_image(iid: str, request: Request):
    """Bild ausliefern; Betrachter nur, wenn es in einem für sie sichtbaren Dashboard steckt."""
    role = guard.user_of(request)["role"]
    if role not in ("admin", "bearbeiter") and iid not in dash_mod.images_used(dash_mod.visible(dash_mod.load(), role)):
        raise HTTPException(404, "Bild nicht gefunden")
    d = dash_images.get(iid)
    if not d:
        raise HTTPException(404, "Bild nicht gefunden")
    return Response(base64.b64decode(d["data"]), media_type=d["mime"], headers=dash_images.HEADERS)


@router.get("/api/dashboards/{did}/live")
def dashboards_live(did: str, request: Request):
    """Aktuelle Werte aller Kacheln, direkt aus dem Speicher statt aus der Datenbank."""
    d = _dash_or_404(did, request)
    tiles = dash_mod.live(d, manager.status(), dbquery.unit_of, time.time())
    al = [t for t in d.get("tiles", []) if t.get("kind") == "alarms"]
    if al:
        feed = watch.alarm_feed()
        if guard.user_of(request)["role"] not in ("admin", "bearbeiter"):   # Fehlertexte (Adressen) nur für Admin/Bearbeiter
            feed = [{**a, "detail": None} if a["kind"] == "fault" else a for a in feed]
        used = {cf for t in d.get("tiles", []) for cf in dash_mod.tile_vars(t)}
        cnames = {c for c, _ in used}
        fkeys = {f"fault:c{c['id']}" for c in store.list_connections() if c["name"] in cnames}
        for t in al:
            lst = feed if t.get("scope") == "all" else [
                a for a in feed if (a["connection"], a["variable"]) in used or a["key"] in fkeys]
            tiles[t["id"]] = {"state": "ok", "alarms": sorted(lst, key=lambda a: -(a.get("since") or 0))[:50]}
    return {"tiles": tiles, "now": time.time()}


@router.post("/api/dashboards/{did}/spark")
async def dashboards_spark(did: str, request: Request):
    """Alles, was die Kacheln aus der Datenbank brauchen: Verlaufslinien/Kurven ("series") und Balken, Heatmap,
    Zeitleiste ("extra"). Die Abfragen laufen nacheinander (belegt also höchstens einen Platz der Grenze für
    gleichzeitige Abfragen), Balken/Heatmap/Zeitleiste kommen aus dem Zwischenspeicher, solange er gilt.

    Die ganze Antwort gilt SPARK_TTL_S für alle Betrachter. Öffnen viele gleichzeitig dasselbe Dashboard, fragt
    nur der erste Aufruf die Datenbank, die anderen warten auf ihn."""
    d = _dash_or_404(did, request)   # Rechte je Aufruf prüfen, der Zwischenspeicher kennt keine Benutzer
    gen = await run_in_threadpool(store.config_gen)
    key = (gen, did, json.dumps([d.get("target"), d.get("tiles")], sort_keys=True))
    lk = (id(asyncio.get_running_loop()), key)
    lock = _spark_locks.setdefault(lk, asyncio.Lock())
    try:
        async with lock:
            hit = _spark_cache.get(key)
            if hit is None or time.monotonic() >= hit[0]:
                data = await _spark(d)
                body = await run_in_threadpool(fastjson.Body, data)
                viewer = _for_viewer(data)
                viewer = body if viewer is data else await run_in_threadpool(fastjson.Body, viewer)
                now = time.monotonic()
                for k in [k for k, h in _spark_cache.items() if now >= h[0]]:
                    del _spark_cache[k]
                hit = _spark_cache[key] = (now + (SPARK_ERR_TTL_S if data.get("error") else SPARK_TTL_S), body, viewer)
        return hit[2 if guard.user_of(request)["role"] == "betrachter" else 1].response(request)
    finally:
        if not lock.locked():
            _spark_locks.pop(lk, None)


SPARK_TTL_S = 30       # die Oberfläche fragt alle 60 s
SPARK_ERR_TTL_S = 10   # Fehler kurz merken, sonst wartet bei gestörter Datenbank jeder Betrachter einzeln auf die Frist
_spark_cache: dict = {}   # (Konfiguration, Dashboard, Inhalt) -> (gültig bis, Body, Body für Betrachter)
_spark_locks: dict = {}


def _for_viewer(data: dict) -> dict:
    """Antwort ohne Meldungen des Datenbanktreibers (Serveradresse, Benutzer). Ohne Fehler dieselbe Antwort."""
    if not data.get("error"):
        return data
    extra = {k: {**x, "error": dbquery.viewer_text(x["error"])} if x.get("error") else x for k, x in data["extra"].items()}
    return {**data, "extra": extra, "error": dbquery.viewer_text(data["error"])}


async def _spark(d: dict) -> dict:
    """Inhalt von /spark aus der Datenbank holen."""
    if not d.get("target") or not store.get_target(d["target"]):
        return {"series": {}, "info": "Keine Datenbank für Verlaufslinien gewählt"}
    out, errs, extra = {}, [], {}
    now = time.time()
    for (rng, c, m, pts), lst in (await run_in_threadpool(dash_mod.spark_groups, d)).items():
        try:
            data, _ = await dbquery.history(d["target"], c, m, sorted({f for _, f in lst}), now - rng, now, pts)
        except HTTPException as e:
            errs.append(str(e.detail))
            continue
        for key, f in lst:
            out[key] = data.get(f, [])
    idx = await run_in_threadpool(dash_mod.var_index)
    for t in d.get("tiles", []):
        if t["kind"] not in ("bars", "heatmap", "timeline"):
            continue
        try:
            extra[t["id"]] = await _dash_extra(d["target"], t, idx, now)
        except HTTPException as e:
            extra[t["id"]] = {"error": str(e.detail)}
            errs.append(str(e.detail))
    return {"series": out, "extra": extra, **({"error": errs[0]} if errs else {})}


async def _dash_extra(target: int, t: dict, idx: dict, now: float) -> dict:
    """Daten einer Balken-, Heatmap- oder Zeitleisten-Kachel (mit Zwischenspeicher)."""
    refs = [dash_mod.var_ref(x["c"], x["f"], idx) for x in t["items"]] if t["kind"] == "timeline" \
        else [dash_mod.var_ref(t["c"], t["f"], idx)]
    mcfg = [meter_mod.active((r[2].get("meter") or {})) and (r[2].get("meter") or {}) for r in refs if r]
    key = dash_data.cache_key(target, t, [[r[0], r[1], dbquery.unit_of(r[2]), r[2].get("meter")] if r else None for r in refs])
    # Öffnen mehrere Geräte dasselbe Dashboard gleichzeitig, rechnet nur der erste Aufruf, die anderen warten auf ihn
    lk = (id(asyncio.get_running_loop()), key)
    lock = _dash_locks.setdefault(lk, asyncio.Lock())
    try:
        async with lock:
            hit = dash_data.cache_get(key, now)
            return hit if hit is not None else await _dash_compute(target, t, refs, mcfg, key, now)
    finally:
        if not lock.locked():
            _dash_locks.pop(lk, None)


_dash_locks: dict = {}


async def _dash_compute(target: int, t: dict, refs: list, mcfg: list, key: str, now: float) -> dict:
    """Daten einer Kachel berechnen und zwischenspeichern."""
    try:
        if t["kind"] == "timeline":
            res = await _dash_timeline(target, t, refs, now)
        elif refs[0] is None:
            res = {"error": "Variable nicht gefunden"}
        elif t["kind"] == "bars":
            res = await _dash_bars(target, t, refs[0], mcfg[0], now)
        else:
            res = await _dash_heatmap(target, t, refs[0], mcfg[0], now)
    except HTTPException as e:
        if e.status_code == 400:   # eine langsame/fehlerhafte Kachel soll nicht bei jedem Abruf alle anderen ausbremsen
            dash_data.cache_put(key, {"error": str(e.detail)}, 120, now)
        raise
    if all(refs):
        dash_data.cache_put(key, res, dash_data.ttl(t), now)
    return res


async def _dash_bars(target, t, ref, mcfg, now):
    """Balken je Zeitraum: Verbrauch bei Zählern, sonst Mittelwert."""
    c, m, v = ref
    per, n, cmp_ = t["period"], t["count"], t["compare"]
    try:
        q0, q1 = dash_data.bar_range(per, n, cmp_, mcfg or None, now)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if mcfg:
        bars = (await dbquery.consumption(target, c, m, [v["name"]], q0, q1, per)).get(v["name"], [])
    else:
        bucket = 3600 if per in ("stunde", "tag", "woche") else 86400
        data, _ = await dbquery.history(target, c, m, [v["name"]], q0, min(q1, now + 60), max(1, (q1 - q0) / bucket))
        bars = dash_data.mean_bars(data.get(v["name"], []), meter_mod.bounds(q0, q1, per))
    return {**dash_data.split_bars(bars, n, cmp_), "mode": "meter" if mcfg else "mean", "unit": dbquery.unit_of(v)}


async def _dash_heatmap(target, t, ref, mcfg, now):
    """Mittelwert je Wochentag und Stunde."""
    c, m, v = ref
    end = meter_mod.bounds(now, now, "stunde")[0]   # nur volle Stunden, die laufende würde das Mittel drücken
    start = end - t["weeks"] * 7 * 86400
    if mcfg:
        vals, a = [], start
        while a < end:   # in Stücken: _consumption liefert höchstens 2000 Balken (12 Wochen = 2016 Stunden)
            b = min(end, a + 4 * 7 * 86400)
            bars = (await dbquery.consumption(target, c, m, [v["name"]], a, b, "stunde")).get(v["name"], [])
            vals += [(x[0], x[2]) for x in bars]
            a = b
    else:
        data, _ = await dbquery.history(target, c, m, [v["name"]], start, end, max(1, (end - start) / 3600))
        vals = [(p[0] / 1000, p[1]) for p in data.get(v["name"], [])]
    return {"m": dash_data.heatmap(vals), "mode": "meter" if mcfg else "mean", "unit": dbquery.unit_of(v)}


def _max_gap(conn: dict, var: dict, bucket: int, target: int) -> float | None:
    """Ab welcher Lücke (s) in der Datenbank ein Zustand als unbekannt gilt; None = nie (nur bei Änderung, ohne Pflichtwert)."""
    on_change, _, heartbeat = collector_mod.write_policy(conn, var)
    if on_change and heartbeat <= 0:
        return None
    gap = max(3 * collector_mod.record_interval(conn, var), 2 * heartbeat if on_change else 0, 2 * bucket, 60)
    if ((store.get_target(target) or {}).get("params") or {}).get("ret_enabled"):
        gap = max(gap, 2 * 3600)   # verdichtete Werte liegen bis zu einer Stunde auseinander
    return gap


async def _dash_timeline(target, t, refs, now):
    """Ein/Aus-Abschnitte je Zeile. Lücken in der Aufzeichnung gelten als unbekannt statt als „läuft weiter“."""
    rng = t["range_s"]
    # höchstens 5 min, sonst verschwinden bei langen Zeiträumen die einzelnen Starts
    bucket = max(1, min(300, int(rng / dash_mod.TIMELINE_POINTS)))
    start = now - rng
    q0 = (start - max(rng * 0.25, 3600)) // bucket * bucket   # davor: Zustand am Anfang (Aufzeichnung bei Änderung)
    groups = {}
    for i, r in enumerate(refs):
        if r:
            groups.setdefault((r[0], r[1]), []).append((i, r[2]["name"]))
    conns = {c["name"]: c for c in store.list_connections()}
    gaps = [_max_gap(conns[r[0]], r[2], bucket, target) if r else None for r in refs]
    rows = [{"error": "Variable nicht gefunden"} if r is None else None for r in refs]
    for (c, m), lst in groups.items():
        t_ = store.get_target(target)
        if not t_:
            raise HTTPException(404, "Datenbank nicht gefunden")
        tgt = TARGET_TYPES[t_["type"]](t_["params"])
        try:
            data = await dbquery.run(tgt, tgt.history, m, c, sorted({f for _, f in lst}), q0, now, bucket, "stats")
        except Exception as e:
            raise dbquery.http_error(e) from None
        finally:
            tgt.close()
        for i, f in lst:
            rows[i] = dash_data.timeline(data.get(f, []), start, now, bucket, t.get("thr", 0.5), gaps[i])
    return {"rows": rows, "start": start * 1000, "end": now * 1000, "bucket_s": bucket}
