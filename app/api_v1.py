"""Stabile, dokumentierte REST-API /api/v1 für Skripte, n8n, Node-RED, Home Assistant & Co.

Nur lesend. Anmeldung per API-Token (Authorization: Bearer dct_…), Basic-Auth oder Sitzung.
Rechte wie in der Oberfläche: Admin und Bearbeiter; Betrachter haben keinen Zugriff.
Die Beschreibungen sind Englisch, weil sie in der OpenAPI-Doku (/api-docs) erscheinen.

Stabilität: Felder werden in v1 nur ergänzt, nie umbenannt oder entfernt.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from . import store

DESCRIPTION = """Read-only REST API of the Datencollector for scripts, n8n, Node-RED, Home Assistant etc.

**Authentication:** `Authorization: Bearer dct_…` with an API token (created by an admin under
*Users → API tokens*, shown only once), or HTTP Basic with username and password. Logged-in browsers
use their session. Rights as in the web UI: admins and editors (*Bearbeiter*); viewers have no access.
Wrong tokens lock the IP address for 5 minutes after 20 attempts.

**Stability:** paths under `/api/v1` keep their fields; new fields may be added.

```
curl -H "Authorization: Bearer $DC_TOKEN" http://tower:8090/api/v1/values?connection=SPS
curl -H "Authorization: Bearer $DC_TOKEN" "http://tower:8090/api/v1/history?connection=SPS&variable=Leistung&start=-24h"
```

**n8n:** node *HTTP Request*, Authentication *Generic Credential Type* → *Bearer Auth* (or *Header Auth*
with name `Authorization` and value `Bearer dct_…`), Method GET, URL as above.
"""

router = APIRouter(prefix="/api/v1", tags=["v1"])
_ctx: dict = {}


def bind(**kw):
    """Abhängigkeiten aus main (Manager, Verlauf, Zieltypen …), um Zirkelimporte zu vermeiden."""
    _ctx.update(kw)


# ---------- Modelle (bilden das OpenAPI-Schema) ----------
class Info(BaseModel):
    version: str = Field(description="Datencollector version")
    api: str = Field("v1", description="API version")
    user: str = Field(description="User the request is authenticated as")
    role: str = Field(description="admin | bearbeiter (editor)")
    auth: str = Field(description="token | basic | session")
    token_name: Optional[str] = Field(None, description="Name of the API token, if one is used")
    token_scope: Optional[str] = Field(None, description="read | write, if an API token is used")
    token_expires: Optional[float] = Field(None, description="Unix time (s) the token expires, null = never")


class Connection(BaseModel):
    id: int
    name: str
    type: str = Field(description="Connection type, e.g. s7plus, modbus_tcp, mqtt")
    enabled: bool = Field(description="Started automatically")
    running: bool
    state: Optional[str] = Field(None, description="verbunden (connected) | fehler (error) | gestoppt (stopped) | …")
    error: Optional[str] = None
    interval_s: Optional[float] = None
    last_read: Optional[float] = Field(None, description="Unix time (s) of the last read cycle")
    measurement: str
    variables: int = Field(description="Number of configured variables")


class Variable(BaseModel):
    id: int
    connection_id: int
    connection: str
    name: str
    enabled: bool
    unit: str = Field("", description="Unit, e.g. W, kWh, °C (empty = none)")
    measurement: str
    meter: Optional[str] = Field(None, description="Meter kind if the variable is a meter reading, else null")


class Value(BaseModel):
    id: int = Field(description="Variable id")
    connection_id: int
    connection: str
    variable: str
    value: Any = Field(None, description="Current value (number, bool or text); null on error")
    unit: str = ""
    ts: float = Field(description="Unix time (s) the value was read")
    time: str = Field(description="Same as ts, ISO 8601 UTC")
    error: Optional[str] = None
    raw: Any = Field(None, description="Raw meter reading if it was corrected or rejected by the meter cleanup")


class Target(BaseModel):
    id: int
    name: str
    type: str = Field(description="influxdb | postgres | mariadb | mssql")
    enabled: bool
    history: bool = Field(description="Can be queried with /api/v1/history")


class Series(BaseModel):
    unit: str = ""
    points: list[list] = Field(description="[[time_ms, value], …] – mean per bucket (max for meters), oldest first")


class History(BaseModel):
    target: int
    connection: str
    start: float = Field(description="Unix time (s)")
    end: float = Field(description="Unix time (s)")
    bucket_s: int = Field(description="Bucket size in seconds")
    series: dict[str, Series]


class Bar(BaseModel):
    start: float = Field(description="Unix time (s), start of the period (local time boundaries)")
    end: float = Field(description="Unix time (s), end of the period")
    consumption: Optional[float] = Field(None, description="end_reading - start_reading (null = no data)")
    start_reading: Optional[float] = None
    end_reading: Optional[float] = None


class ConsumptionSeries(BaseModel):
    unit: str = ""
    bars: list[Bar]


class Consumption(BaseModel):
    target: int
    connection: str
    period: str
    series: dict[str, ConsumptionSeries]


class Alarm(BaseModel):
    key: str = Field(description="Stable id: limit:<rule>, anomaly:<rule> or fault:<source>")
    kind: str = Field(description="limit (limit alarm) | anomaly | fault (connection, database, buffer, backup …)")
    name: str = Field(description="Rule name or name of the disturbed component")
    connection: Optional[str] = None
    variable: Optional[str] = None
    value: Any = Field(None, description="Current value (limit) or quotient of the anomaly window")
    unit: str = ""
    since: Optional[float] = Field(None, description="Unix time (s) the alarm or fault started")
    detail: Optional[str] = Field(None, description="Condition (limit) or error text (fault)")


class Alarms(BaseModel):
    now: float = Field(description="Server time, Unix (s)")
    alarms: list[Alarm] = Field(description="Currently active alarms and faults")


# ---------- Hilfen ----------
_REL = re.compile(r"^-(\d+(?:\.\d+)?)\s*(s|m|min|h|d|w)$")
_REL_S = {"s": 1, "m": 60, "min": 60, "h": 3600, "d": 86400, "w": 604800}


def parse_time(v: Optional[str], default: float, now: float | None = None) -> float:
    """Unix-Sekunden (oder -Millisekunden), ISO 8601, 'now' oder relativ wie -24h, -7d, -30m."""
    now = time.time() if now is None else now
    if v is None or str(v).strip() == "":
        return default
    s = str(v).strip()
    if s == "now":
        return now
    m = _REL.match(s)
    if m:
        return now - float(m.group(1)) * _REL_S[m.group(2)]
    try:
        x = float(s)
        if x != x or x in (float("inf"), float("-inf")):
            raise ValueError
        return x / 1000 if x > 1e11 else x
    except ValueError:
        pass
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(400, f"Invalid time '{s[:40]}': use unix seconds, ISO 8601, 'now' or e.g. -24h")
    if d.tzinfo is None:
        d = d.astimezone()      # ohne Zeitzone = Ortszeit des Collectors
    return d.timestamp()


def _range(start, end, default_span):
    now = time.time()
    e = parse_time(end, now, now)
    s = parse_time(start, e - default_span, now)
    if s >= e:
        raise HTTPException(400, "start must be before end")
    if e - s > 20 * 366 * 86400:
        raise HTTPException(400, "Time range too large (max. 20 years)")
    return s, e


def _conn(ref: str) -> dict:
    """Verbindung über id oder Name."""
    conns = store.list_connections()
    c = next((x for x in conns if x["name"] == ref), None)
    if c is None and str(ref).isdigit():
        c = next((x for x in conns if x["id"] == int(ref)), None)
    if c is None:
        raise HTTPException(404, "Connection not found")
    return c


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _history_targets():
    tt = _ctx["target_types"]
    return [t for t in store.list_targets() if tt.get(t["type"]) and tt[t["type"]].supports_history]


def _pick_target(c: dict, target: Optional[int]) -> int:
    hist = _history_targets()
    if target is not None:
        if not any(t["id"] == target for t in hist):
            raise HTTPException(404, "Database not found or cannot be queried")
        return target
    assigned = c.get("targets") or []
    for t in hist:
        if t["enabled"] and (not assigned or t["id"] in assigned):
            return t["id"]
    raise HTTPException(404, "No database with history for this connection – pass ?target=")


def _vars(c: dict, names: list[str]) -> list[dict]:
    vs = store.list_variables(c["id"])
    if not names:
        raise HTTPException(400, "Pass at least one ?variable=")
    out = []
    for n in names:
        v = next((x for x in vs if x["name"] == n), None)
        if v is None:
            raise HTTPException(404, f"Variable '{n[:80]}' not found in connection '{c['name']}'")
        out.append(v)
    return out


def _meas(c, v):
    return v.get("measurement") or c.get("measurement") or c["name"]


# ---------- Endpunkte ----------
@router.get("/info", response_model=Info, summary="Version and current authentication")
def info(request: Request):
    u = request.state.user
    t = u.get("_token") or {}
    return Info(version=_ctx["version"], user=u["username"], role=u["role"],
                auth="token" if t else ("session" if request.cookies.get("dc_session") else "basic"),
                token_name=t.get("name"), token_scope=t.get("scope"), token_expires=t.get("expires"))


@router.get("/alarms", response_model=Alarms, summary="Active alarms and faults",
            description="Limit alarms and anomalies in state *Alarm* and disturbed connections/databases. "
                        "Used by the Android app for notifications; also handy for scripts.")
def alarms():
    return Alarms(now=time.time(), alarms=_ctx["alarm_feed"]())


@router.get("/connections", response_model=list[Connection], summary="List connections with their state")
def connections():
    st = _ctx["manager"].status()
    out = []
    for c in store.list_connections():
        s = st.get(c["id"]) or {}
        out.append(Connection(id=c["id"], name=c["name"], type=c["type"], enabled=bool(c["enabled"]),
                              running=bool(s.get("running")), state=s.get("state"), error=s.get("error"),
                              interval_s=c.get("interval_s"), last_read=s.get("last_read"),
                              measurement=c.get("measurement") or c["name"],
                              variables=len(store.list_variables(c["id"]))))
    return out


@router.get("/variables", response_model=list[Variable], summary="List variables")
def variables(connection: Optional[str] = Query(None, description="Connection id or name (all if empty)")):
    conns = [_conn(connection)] if connection else store.list_connections()
    unit_of = _ctx["unit_of"]
    out = []
    for c in conns:
        for v in store.list_variables(c["id"]):
            m = (v.get("meter") or {}).get("kind")
            out.append(Variable(id=v["id"], connection_id=c["id"], connection=c["name"], name=v["name"],
                                enabled=bool(v["enabled"]), unit=unit_of(v), measurement=_meas(c, v), meter=m or None))
    return out


def _values(conns, names=None, vid=None):
    st = _ctx["manager"].status()
    unit_of = _ctx["unit_of"]
    out = []
    for c in conns:
        vals = (st.get(c["id"]) or {}).get("values") or {}
        for v in store.list_variables(c["id"]):
            if vid is not None and v["id"] != vid:
                continue
            if names and v["name"] not in names:
                continue
            e = vals.get(str(v["id"]))
            if not e:
                continue
            out.append(Value(id=v["id"], connection_id=c["id"], connection=c["name"], variable=v["name"],
                             value=e.get("value"), unit=unit_of(v), ts=e["ts"], time=_iso(e["ts"]),
                             error=e.get("error"), raw=e.get("raw")))
    return out


@router.get("/values", response_model=list[Value], summary="Current values (last read cycle)",
            description="Only variables of running connections that have been read at least once.")
def values(connection: Optional[str] = Query(None, description="Connection id or name (all if empty)"),
           variable: list[str] = Query([], description="Variable name(s), repeatable (all if empty)")):
    conns = [_conn(connection)] if connection else store.list_connections()
    return _values(conns, set(variable) or None)


@router.get("/values/{vid}", response_model=Value, summary="Current value of one variable")
def value(vid: int):
    v = store.get_variable(vid)
    if not v:
        raise HTTPException(404, "Variable not found")
    c = store.get_connection(v["connection_id"])
    r = _values([c], vid=vid) if c else []
    if not r:
        raise HTTPException(404, "No current value (connection stopped or not read yet)")
    return r[0]


@router.get("/targets", response_model=list[Target], summary="List databases (without credentials)")
def targets_list():
    tt = _ctx["target_types"]
    return [Target(id=t["id"], name=t["name"], type=t["type"], enabled=bool(t["enabled"]),
                   history=bool(tt.get(t["type"]) and tt[t["type"]].supports_history)) for t in store.list_targets()]


@router.get("/history", response_model=History, summary="Historic values from a database",
            description="Mean per bucket (bucket = (end-start)/points), meters: highest reading per bucket. "
                        "Times: unix seconds/milliseconds, ISO 8601 (without zone = local time of the collector), "
                        "'now' or relative like -24h, -7d, -30m. Default: last 24 hours.")
async def history(connection: str = Query(description="Connection id or name"),
                  variable: list[str] = Query(description="Variable name(s), repeatable, max. 20"),
                  start: Optional[str] = Query(None, description="Default: end - 24h"),
                  end: Optional[str] = Query(None, description="Default: now"),
                  points: int = Query(800, ge=10, le=5000, description="Approx. number of points per variable"),
                  target: Optional[int] = Query(None, description="Database id (default: first database with history of this connection)")):
    if len(variable) > 20:
        raise HTTPException(400, "Max. 20 variables per request")
    c = _conn(connection)
    vs = _vars(c, variable)
    tid = _pick_target(c, target)
    s, e = _range(start, end, 86400)
    unit_of = _ctx["unit_of"]
    series, bucket = {}, 1
    by_meas: dict[str, list[dict]] = {}
    for v in vs:
        by_meas.setdefault(_meas(c, v), []).append(v)
    for meas, group in by_meas.items():
        data, bucket = await _ctx["history"](tid, c["name"], meas, [v["name"] for v in group], s, e, points)
        for v in group:
            series[v["name"]] = Series(unit=unit_of(v), points=data.get(v["name"], []))
    return History(target=tid, connection=c["name"], start=s, end=e, bucket_s=bucket, series=series)


@router.get("/consumption", response_model=Consumption, summary="Consumption per period from meter readings",
            description="Like History → Consumption in the web UI: consumption per hour/day/week/month/year "
                        "from the cleaned meter reading. Period boundaries in local time. Default: last 7 days.")
async def consumption(connection: str = Query(description="Connection id or name"),
                      variable: list[str] = Query(description="Meter variable name(s), repeatable, max. 8"),
                      period: str = Query("tag", pattern="^(stunde|tag|woche|monat|jahr)$",
                                          description="stunde (hour) | tag (day) | woche (week) | monat (month) | jahr (year)"),
                      start: Optional[str] = Query(None, description="Default: end - 7 days"),
                      end: Optional[str] = Query(None, description="Default: now"),
                      target: Optional[int] = Query(None, description="Database id (default: first database with history)")):
    if len(variable) > 8:
        raise HTTPException(400, "Max. 8 variables per request")
    c = _conn(connection)
    vs = _vars(c, variable)
    tid = _pick_target(c, target)
    s, e = _range(start, end, 7 * 86400)
    unit_of = _ctx["unit_of"]
    series = {}
    by_meas: dict[str, list[dict]] = {}
    for v in vs:
        by_meas.setdefault(_meas(c, v), []).append(v)
    for meas, group in by_meas.items():
        bars = await _ctx["consumption"](tid, c["name"], meas, [v["name"] for v in group], s, e, period)
        for v in group:
            series[v["name"]] = ConsumptionSeries(unit=unit_of(v), bars=[
                Bar(start=b[0], end=b[1], consumption=b[2], start_reading=b[3], end_reading=b[4])
                for b in bars.get(v["name"], [])])
    return Consumption(target=tid, connection=c["name"], period=period, series=series)
