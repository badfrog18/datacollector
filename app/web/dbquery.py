"""Leseabfragen auf die Messwert-Datenbanken.

Verlauf, Verbrauch, Dashboards, REST-API und MCP laufen alle hier durch, damit die Grenzen für gleichzeitige
Abfragen und die Gesamtfrist überall gelten.
"""
from __future__ import annotations

import asyncio
import contextvars
import math
import re
import time
import types

from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool

from .. import diag, meter as meter_mod, retention, store
from ..targets import TARGET_TYPES


def unit_of(v) -> str:
    """Einheit der Variable; Variablen von vor v0.24 hatten sie nur beim Zähler."""
    v = v or {}
    return v.get("unit") or ((v.get("meter") or {}).get("unit") if (v.get("meter") or {}).get("kind") else "") or ""


def steps(t) -> list[list[int]]:
    """Verdichtung einer Datenbank als [[alter_s, abstand_s], …]: Ältere Werte liegen mindestens so weit auseinander,
    das ist keine Lücke. Leer ohne Verdichtung."""
    try:
        c = retention.cfg((t or {}).get("params"))
    except retention.RetentionError:
        return []
    return [[days * 86400, step] for days, step in retention.stages(c)] if c["enabled"] and retention.confirmed(t) else []


def var_cfg(connection, field):
    """Variable über Verbindungs- und Variablennamen suchen. Die Datenbank kennt nur Namen, keine IDs."""
    c = next((x for x in store.list_connections() if x["name"] == connection), None)
    return next((x for x in store.list_variables(c["id"]) if x["name"] == field), None) if c else None


def _meter_cfg(connection, field):
    """Zähler-Einstellungen der Variable, leer wenn sie kein Zähler ist."""
    return (var_cfg(connection, field) or {}).get("meter") or {}


MAX_RANGE_S = 20 * 366 * 86400
MAX_TS = 253_000_000_000    # ~ Jahr 9990, darüber scheitert datetime


def _check_range(start, end):
    """Zeitbereich einer Abfrage: endlich, ab 1970, start < end, höchstens 20 Jahre (sonst 400 statt 500)."""
    try:
        start, end = float(start), float(end)
    except (TypeError, ValueError):
        raise HTTPException(400, "Zeitbereich: Zahl erwartet") from None
    if not (math.isfinite(start) and math.isfinite(end)) or start < 0 or end > MAX_TS:
        raise HTTPException(400, "Zeitbereich ungültig")
    if start >= end:
        raise HTTPException(400, "Zeitbereich: Beginn muss vor dem Ende liegen")
    if end - start > MAX_RANGE_S:
        raise HTTPException(400, "Zeitbereich zu groß (höchstens 20 Jahre)")


async def consumption(target_id, connection, measurement, fields, start, end, period):
    """Verbrauch je Zeitraum aus dem (bereinigten) Zählerstand: {feld: [[von, bis, verbrauch, stand_von, stand_bis]]}"""
    _check_range(start, end)
    t = store.get_target(target_id)
    if not t:
        raise HTTPException(404, "Datenbank nicht gefunden")
    if period not in meter_mod.PERIODS:
        raise HTTPException(400, "Unbekannter Zeitraum")
    cfgs = {f: _meter_cfg(connection, f) for f in fields}
    try:
        bnds = {f: meter_mod.bounds(start, end, period, cfgs[f]) for f in fields}
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if any(len(b) > 2000 for b in bnds.values()):
        raise HTTPException(400, "Zu viele Balken – größeren Zeitraum je Balken wählen")
    q0 = min(b[0] for b in bnds.values()) - (7 * 86400 if period != "stunde" else 86400)   # Stand davor
    q1 = max(b[-1] for b in bnds.values())
    q1 = min(q1, time.time() + 60)
    if q0 >= q1:   # Zeitraum in der Zukunft: Die Datenbank würde ihn ablehnen
        return {f: [] for f in fields}
    bucket = meter_mod.bucket_for(period, q0, q1)
    tgt = TARGET_TYPES[t["type"]](t["params"])
    try:
        data = await run(tgt, tgt.history, measurement, connection, fields, q0, q1, bucket, "max")
    except Exception as e:
        raise http_error(e) from None
    finally:
        tgt.close()
    return {f: meter_mod.consumption(data.get(f, []), bnds[f]) for f in fields}


# Jede Abfrage belegt einen Thread des Threadpools. Ohne Grenze konnte ein Token mit vielen parallelen Abfragen
# gegen eine hängende Datenbank alle Threads belegen und Oberfläche/API für alle blockieren.
DB_MAX_TOTAL = 8        # gleichzeitige Datenbank-Abfragen insgesamt
DB_MAX_USER = 3         # je Benutzer/Token
DB_WAIT_S = 20          # so lange auf einen freien Platz warten, dann 429
DB_CALL_BUDGET_S = 60   # Gesamtfrist je Aufruf (alle Einzelabfragen zusammen)
_db_req: contextvars.ContextVar = contextvars.ContextVar("dc_db_req", default=None)   # (Schlüssel, Frist)
_db_busy: dict = {"_total": 0}


def set_request_ctx(user: dict | None):
    """Je Anfrage (Middleware): wer fragt, und bis wann alle Datenbank-Abfragen dieses Aufrufs fertig sein müssen."""
    key = None
    if user:
        key = f"{user.get('username', '?')}:{(user.get('_token') or {}).get('id', '')}"
    _db_req.set((key, time.monotonic() + DB_CALL_BUDGET_S))


async def run(tgt, fn, *args):
    """fn(*args) im Threadpool, begrenzt (insgesamt/je Benutzer) und mit Gesamtfrist des Aufrufs."""
    ctx = _db_req.get()
    key, deadline = ctx if ctx else (None, None)
    if deadline is not None and time.monotonic() > deadline:
        raise TimeoutError("Gesamtfrist der Abfrage überschritten")
    give_up = time.monotonic() + DB_WAIT_S
    while _db_busy["_total"] >= DB_MAX_TOTAL or (key is not None and _db_busy.get(key, 0) >= DB_MAX_USER):
        if time.monotonic() > give_up:
            raise HTTPException(429, "Zu viele gleichzeitige Datenbank-Abfragen – bitte gleich noch einmal",
                                headers={"Retry-After": "10"})
        await asyncio.sleep(0.05)
    _db_busy["_total"] += 1
    if key is not None:
        _db_busy[key] = _db_busy.get(key, 0) + 1
    tgt.deadline = deadline
    try:
        return await run_in_threadpool(fn, *args)
    finally:
        _db_busy["_total"] -= 1
        if key is not None:
            _db_busy[key] -= 1
            if _db_busy[key] <= 0:
                _db_busy.pop(key, None)


async def run_job(fn, *args):
    """Wie run(), für Aufrufe, die ihre Datenbank selbst öffnen (Bericht, Vorschau der Aufbewahrung). fn bekommt die
    Gesamtfrist als deadline."""
    holder = types.SimpleNamespace(deadline=None)
    return await run(holder, lambda: fn(*args, deadline=holder.deadline))


def http_error(e: Exception) -> HTTPException:
    """Fehler einer Abfrage in die passende HTTP-Antwort übersetzen (504 bei Fristüberschreitung, sonst 400)."""
    if isinstance(e, HTTPException):
        return e
    if isinstance(e, TimeoutError):
        return HTTPException(504, "Abfrage dauert zu lange (Gesamtfrist 60 s) – Zeitraum oder Variablen eingrenzen")
    return HTTPException(400, _db_err(e))


def viewer_text(text: str) -> str:
    """Fehlertext für Betrachter: Meldungen des Datenbanktreibers („OperationalError: …“) nennen Server, Port und
    Benutzer, dafür steht ein allgemeiner Satz. Eigene Meldungen bleiben."""
    return "Datenbank-Abfrage fehlgeschlagen (Einzelheiten sehen Admin und Bearbeiter)" if re.match(r"\w+: ", text) else text


def _db_err(e: Exception) -> str:
    """Fehlermeldung einer Datenbankabfrage: erste Zeile, Zugangsdaten maskiert."""
    return f"{type(e).__name__}: {diag.redact(str(e).splitlines()[0] if str(e) else '')}"[:500]


async def history(target_id, connection, measurement, fields, start, end, points, agg="mean"):
    """Verlauf, auf etwa die gewünschte Anzahl Punkte verdichtet. Liefert (Daten je Feld, Rasterweite in s)."""
    t = store.get_target(target_id)
    if not t:
        raise HTTPException(404, "Datenbank nicht gefunden")
    _check_range(start, end)
    if not fields:
        return {}, 1
    span = max(1.0, end - start)
    bucket = max(1, int(span / points))
    tgt = TARGET_TYPES[t["type"]](t["params"])
    try:
        data = await run(tgt, tgt.history, measurement, connection, fields, start, end, bucket, agg)
    except Exception as e:
        raise http_error(e) from None
    finally:
        tgt.close()
    return data, bucket


async def extremes(target_id, connection, measurement, fields, start, end):
    """Exakte Kennwerte je Variable über den Zeitraum (Übersicht /api/v1/summary, MCP get_summary)."""
    t = store.get_target(target_id)
    if not t:
        raise HTTPException(404, "Datenbank nicht gefunden")
    _check_range(start, end)
    if not fields:
        return {}
    tgt = TARGET_TYPES[t["type"]](t["params"])
    try:
        return await run(tgt, tgt.extremes, measurement, connection, fields, start, end)
    except Exception as e:
        raise http_error(e) from None
    finally:
        tgt.close()


async def stored_fields(target_id, connection, measurements, start, end):
    """Felder, die zu einer Verbindung in der Datenbank liegen (auch gelöschte/umbenannte Variablen)."""
    t = store.get_target(target_id)
    if not t:
        raise HTTPException(404, "Datenbank nicht gefunden")
    _check_range(start, end)
    tgt = TARGET_TYPES[t["type"]](t["params"])
    try:
        return await run(tgt, tgt.stored_fields, measurements, connection, start, end)
    except Exception as e:
        raise http_error(e) from None
    finally:
        tgt.close()


def history_target_ids():
    """IDs der Datenbanken, aus denen ein Verlauf gelesen werden kann."""
    return {t["id"] for t in store.list_targets() if TARGET_TYPES.get(t["type"]) and TARGET_TYPES[t["type"]].supports_history}
