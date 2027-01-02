"""Benachrichtigungen: Kanäle, Grenzwert-Alarme und Anomalie-Erkennung.

Die Auswertung läuft im Monitor (watch.py), hier werden nur Regeln und Einstellungen verwaltet.
"""
from __future__ import annotations

import time
import types
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field as PField

from .. import alarms as alarms_mod, anomaly as anomaly_mod, diag, notify, secretutil, store
from ..targets import TARGET_TYPES
from . import common, dbquery, watch

router = APIRouter()


@router.get("/api/notify")
def get_notify():
    """Alles für den Reiter Benachrichtigung: Einstellungen (maskiert), Regeln und ihr aktueller Zustand."""
    return {**notify.masked_cfg(), "monitor": watch.monitor.snapshot(),
            "alarms": [{**r, "text": alarms_mod.describe(r)} for r in alarms_mod.get_rules()],
            "alarm_state": watch.monitor.alarm_snapshot(),
            "anomalies": anomaly_mod.get_rules(),
            "anomaly_state": watch.monitor.anomaly_snapshot(),
            "channel_types": {k: {"label": v["label"], "fields": [f.to_dict() for f in v["fields"]]}
                              for k, v in notify.CHANNEL_TYPES.items()}}


class NotifySettings(BaseModel):
    enabled: bool = True
    delay_min: float = PField(5, ge=0)
    recovery: bool = True
    repeat_h: float = PField(0, ge=0)
    db_warn_pct: float | None = PField(None, ge=0, le=100)   # 0 = aus; fehlt das Feld, bleibt der Wert
    lang: str = PField("de", pattern=r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")


class ChannelIn(BaseModel):
    id: str | None = PField(None, max_length=32, pattern=r"^[0-9A-Za-z_-]*$")
    name: str
    type: str
    enabled: bool = True
    params: dict[str, Any] = {}


def _check_channel(ch: ChannelIn):
    """Kanaltyp und Pflichtfelder prüfen."""
    t = notify.CHANNEL_TYPES.get(ch.type)
    if not t:
        raise HTTPException(400, "Unbekannter Kanal")
    for f in t["fields"]:
        if f.required and not str(ch.params.get(f.key, "")).strip():
            raise HTTPException(400, f"Feld '{f.label}' fehlt")


@router.put("/api/notify/settings")
def put_notify_settings(s_: NotifySettings):
    """Einstellungen speichern. Felder, die ein älterer Client nicht mitschickt, behalten ihren Wert."""
    cfg = notify.get_cfg()
    cfg.update(s_.model_dump(exclude_none=True))
    notify.save_cfg(cfg)
    return {"ok": True}


@router.post("/api/notify/channels")
def save_channel(ch: ChannelIn):
    """Kanal anlegen oder ändern."""
    _check_channel(ch)
    cfg = notify.get_cfg()
    old = next((c for c in cfg["channels"] if ch.id and c["id"] == ch.id), None)
    try:
        new = notify.merge_channel(ch.model_dump(), old)
    except secretutil.SecretReuseError as e:
        raise HTTPException(400, str(e))
    cfg["channels"] = [c for c in cfg["channels"] if c["id"] != new["id"]] + [new]
    notify.save_cfg(cfg)
    return {"id": new["id"]}


@router.delete("/api/notify/channels/{chid}")
def delete_channel(chid: str):
    """Kanal löschen."""
    cfg = notify.get_cfg()
    cfg["channels"] = [c for c in cfg["channels"] if c["id"] != chid]
    notify.save_cfg(cfg)
    return {"ok": True}


class AlarmIn(BaseModel):
    id: str | None = PField(None, max_length=16, pattern=r"^[0-9a-f]*$")
    name: str = PField(max_length=100)
    enabled: bool = True
    vid: int
    op: str
    limit: float | str | None = None
    hyst: float = 0
    delay_min: float = PField(0, ge=0, le=7 * 24 * 60)
    window_from: str = ""
    window_to: str = ""


@router.post("/api/notify/alarms")
def save_alarm(a: AlarmIn):
    """Grenzwert-Alarm anlegen oder ändern."""
    try:
        rule = alarms_mod.clean_rule(a.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not store.get_variable(rule["vid"]):
        raise HTTPException(400, "Variable nicht gefunden")
    rules = alarms_mod.get_rules()
    if not any(r["id"] == rule["id"] for r in rules) and len(rules) >= alarms_mod.MAX_RULES:
        raise HTTPException(400, f"Höchstens {alarms_mod.MAX_RULES} Regeln")
    alarms_mod.save_rules([r for r in rules if r["id"] != rule["id"]] + [rule])
    watch.monitor.reset_alarm(rule["id"])   # geänderte Regel beginnt von vorn
    return {"id": rule["id"]}


@router.delete("/api/notify/alarms/{rid}")
def delete_alarm(rid: str):
    """Grenzwert-Alarm löschen."""
    alarms_mod.save_rules([r for r in alarms_mod.get_rules() if r["id"] != rid])
    watch.monitor.reset_alarm(rid)
    return {"ok": True}


class AnomalyIn(BaseModel):
    id: str | None = PField(None, max_length=16, pattern=r"^[0-9a-f]*$")
    name: str = PField(max_length=100)
    enabled: bool = True
    vid: int
    mode: str = PField("level", max_length=10)
    ref_vid: int | None = None
    ref_min: float = 0
    on_above: float = 0
    slot_min: int = 60
    profile: str = PField("day", max_length=10)
    direction: str = PField("both", max_length=5)
    k: float = 4
    min_dev: float | None = None
    slots: int = 2
    learn_days: int = 28
    min_samples: int = 5
    window_from: str = PField("", max_length=5)
    window_to: str = PField("", max_length=5)


def _anomaly_rule(rid: str) -> dict:
    """Anomalie-Regel laden oder mit 404 abbrechen."""
    r = next((x for x in anomaly_mod.get_rules() if x["id"] == rid), None)
    if not r:
        raise HTTPException(404, "Regel nicht gefunden")
    return r


@router.post("/api/notify/anomalies")
def save_anomaly(a: AnomalyIn):
    """Anomalie-Regel anlegen oder ändern."""
    try:
        rule = anomaly_mod.clean_rule(a.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    for vid in (rule["vid"], rule.get("ref_vid")):
        if vid and not store.get_variable(vid):
            raise HTTPException(400, "Variable nicht gefunden")
    rules = anomaly_mod.get_rules()
    if not any(r["id"] == rule["id"] for r in rules) and len(rules) >= anomaly_mod.MAX_RULES:
        raise HTTPException(400, f"Höchstens {anomaly_mod.MAX_RULES} Regeln")
    anomaly_mod.save_rules([r for r in rules if r["id"] != rule["id"]] + [rule])
    # Gelerntes Profil bleibt, solange Variable/Art/Raster/Profil gleich bleiben (Fingerabdruck im Zustand)
    return {"id": rule["id"]}


@router.delete("/api/notify/anomalies/{rid}")
def delete_anomaly(rid: str):
    """Anomalie-Regel löschen."""
    anomaly_mod.save_rules([r for r in anomaly_mod.get_rules() if r["id"] != rid])
    watch.monitor.anomaly.reset(rid, forget=True)
    return {"ok": True}


@router.post("/api/notify/anomalies/{rid}/reset")
def reset_anomaly(rid: str):
    """Gelerntes verwerfen und neu lernen."""
    _anomaly_rule(rid)
    watch.monitor.anomaly.reset(rid, forget=True)
    return {"ok": True}


@router.get("/api/notify/anomalies/{rid}/profile")
def anomaly_profile(rid: str):
    """Gelerntes Tagesprofil für die Anzeige."""
    return watch.monitor.anomaly.profile(_anomaly_rule(rid), time.time())


class AnomalyLearn(BaseModel):
    target: int


def _var_series(vid: int):
    """(verbindungsname, measurement, feld) einer Variable für den Verlauf."""
    v = store.get_variable(vid)
    c = store.get_connection(v["connection_id"]) if v else None
    if not v or not c:
        raise HTTPException(400, "Variable nicht gefunden")
    return c["name"], v.get("measurement") or c.get("measurement") or c["name"], v["name"]


@router.post("/api/notify/anomalies/{rid}/learn")
async def learn_anomaly(rid: str, q: AnomalyLearn):
    """Profil sofort aus dem vorhandenen Verlauf lernen, statt tagelang auf neue Werte zu warten."""
    r = _anomaly_rule(rid)
    t = store.get_target(q.target)
    if not t or q.target not in dbquery.history_target_ids():
        raise HTTPException(400, "Datenbank ohne Verlauf")
    now = time.time()
    slot_s = r["slot_min"] * 60
    end = anomaly_mod.slot_of(now, slot_s)[0]
    start = end - r["learn_days"] * 86400
    bucket = 60 if r["mode"] == "cycles" else slot_s
    agg = "max" if r["mode"] == "cycles" else "mean"

    def fetch(vid):
        """Werte einer Variable über den ganzen Lernzeitraum holen."""
        conn, meas, field = _var_series(vid)
        tgt = TARGET_TYPES[t["type"]](t["params"])
        try:
            out = []
            a = start
            while a < end:   # wochenweise, damit einzelne Abfragen klein bleiben
                b = min(end, a + 7 * 86400)
                out += tgt.history(meas, conn, [field], a, b - 0.001, bucket, agg).get(field, [])
                a = b
            return out
        finally:
            tgt.close()

    def fetch_all():
        return fetch(r["vid"]), fetch(r["ref_vid"]) if r.get("ref_vid") else None

    try:
        # Über dbquery.run, damit das Anlernen bei den gleichzeitigen Abfragen mitzählt (Oberfläche und MCP). Die
        # Gesamtfrist bekommt die Datenbank bewusst nicht: 120 Lerntage aus Minutenwerten dürfen länger dauern.
        series, ref = await dbquery.run(types.SimpleNamespace(), fetch_all)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, diag.redact(f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}")[:500])
    n = watch.monitor.anomaly.learn_history(r, series, ref, bucket, now)
    return {"samples": n, "learn_pct": watch.monitor.anomaly.learn_pct(r, watch.monitor.anomaly.state(r))}


@router.post("/api/notify/test")
async def test_channel(ch: ChannelIn):
    """Testnachricht mit den Werten aus dem Formular senden."""
    _check_channel(ch)
    old = next((c for c in notify.get_cfg()["channels"] if ch.id and c["id"] == ch.id), None)
    try:
        full = notify.merge_channel(ch.model_dump(), old)
    except secretutil.SecretReuseError as e:
        raise HTTPException(400, str(e))
    res = await common.run_probe(notify.send, [full], "Datencollector: Testnachricht",
                                  "Wenn du das liest, funktioniert die Benachrichtigung. 👍")
    r = res.get(full["name"], "?")
    return {"ok": r == "ok", "result": r}
