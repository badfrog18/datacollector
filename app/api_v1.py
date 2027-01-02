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

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from . import eventlog, store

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
DB_RATE_PER_MIN = 120   # Datenbank-Abfragen (history/summary/stored/consumption) je Benutzer/Token und Minute


def _db_rate(request: Request):
    """Teure Datenbank-Abfragen begrenzen (wie /mcp), damit ein Token sie nicht beliebig stapeln kann."""
    from .mcp_server import _Rate
    global _DB_RATE
    if _DB_RATE is None:
        _DB_RATE = _Rate(DB_RATE_PER_MIN)
    u = getattr(request.state, "user", None) or {}
    key = f"{u.get('username', '?')}:{(u.get('_token') or {}).get('id', '')}"
    if not _DB_RATE.allow(key):
        raise HTTPException(429, f"Too many database queries (max. {DB_RATE_PER_MIN}/min)", headers={"Retry-After": "30"})


_DB_RATE = None
_LIMITED = [Depends(_db_rate)]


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
    record_status: bool = Field(False, description="Connection status is recorded as a variable of its own "
                                                   "(1 = read in this cycle, 0 = reading not possible)")
    folder: list[str] = Field([], description="Folder in the device tree, top level first, up to 4 levels (empty = none)")


class Variable(BaseModel):
    id: int
    connection_id: int
    connection: str
    name: str
    enabled: bool
    unit: str = Field("", description="Unit, e.g. W, kWh, °C (empty = none)")
    measurement: str
    meter: Optional[str] = Field(None, description="Meter kind if the variable is a meter reading, else null")
    connection_status: bool = Field(False, description="true = not read from the device, this is the recorded connection status (1/0)")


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


class DbUsage(BaseModel):
    size_bytes: Optional[int] = Field(None, description="Used space (null = not measured yet or not available, see error)")
    limit_bytes: Optional[int] = Field(None, description="Known maximum size (null = unknown or unlimited)")
    limit_kind: Optional[str] = Field(None, description="max_size (configured, oldest values are deleted when reached) | "
                                                        "disk (free disk space minus a reserve, internal database "
                                                        "deletes its oldest values when reached) | edition (SQL Server Express) | "
                                                        "files (maximum file size in SQL Server)")
    size_pct: Optional[float] = None
    growth_bytes_day: Optional[int] = Field(None, description="Trend of the last 7 days, available after 24 h")
    full_in_days: Optional[float] = Field(None, description="Estimate if growth stays the same (null = no limit, no "
                                                            "growth, more than 10 years or too little data)")
    measured_at: Optional[float] = Field(None, description="Unix time of the last measurement (every 10 min)")
    error: Optional[str] = Field(None, description="Why the size is not available, e.g. missing permission")
    rate_in_min: float = Field(0, description="Incoming records per minute (5 min mean)")
    rate_out_min: float = Field(0, description="Written records per minute (5 min mean)")
    busy_pct: float = Field(0, description="Share of time spent writing (5 min mean); near 100 the database cannot keep up")
    write_ms_avg: Optional[float] = Field(None, description="Mean duration of the last 60 write batches")
    write_ms_max: Optional[float] = None
    buffered: int = Field(0, description="Records waiting in the buffer")
    buffer_pct: float = Field(0, description="Fill level of the disk buffer relative to buffer_limit_mb")
    buffer_mb: float = Field(0, description="Disk space used by the buffer")
    buffer_limit_mb: Optional[float] = Field(None, description="Size the buffer may currently reach: configured size, "
                                                               "or less if the free disk space does not allow it")
    buffer_disk_limited: bool = Field(False, description="True = limited by free disk space, not by the configured size")


class Target(BaseModel):
    id: int
    name: str
    type: str = Field(description="sqlite (internal database) | influxdb (2.x) | influxdb3 (3.x) | postgres | timescaledb | mariadb | mssql")
    enabled: bool
    history: bool = Field(description="Can be queried with /api/v1/history")
    usage: Optional[DbUsage] = Field(None, description="Storage and write load (null = disabled)")


class Stats(BaseModel):
    n: int = Field(description="Number of stored values in the range")
    min: Optional[float] = Field(None, description="Lowest stored value (exact, not a bucket mean)")
    max: Optional[float] = Field(None, description="Highest stored value (exact, not a bucket mean)")
    mean: Optional[float] = Field(None, description="Mean of all stored values (not time-weighted: with "
                                                    "'write on change' busy phases weigh more)")
    min_time: Optional[str] = Field(None, description="When the minimum occurred, ISO 8601 UTC (/summary: exact first "
                                                      "occurrence; /history: start of its bucket)")
    max_time: Optional[str] = Field(None, description="When the maximum occurred, same as min_time")


class Series(BaseModel):
    unit: str = ""
    points: list[list] = Field(description="[[time_ms, mean], …] per bucket, oldest first; "
                                           "with agg=minmax [[time_ms, mean, min, max, count], …]")
    stats: Optional[Stats] = Field(None, description="Whole range, only with agg=minmax")


class History(BaseModel):
    target: int
    connection: str
    start: float = Field(description="Unix time (s)")
    end: float = Field(description="Unix time (s)")
    bucket_s: int = Field(description="Bucket size in seconds")
    series: dict[str, Series]


class VariableSummary(BaseModel):
    variable: str
    measurement: str
    unit: str = ""
    enabled: bool
    stats: Stats
    on_change: bool = Field(False, description="Written only on change: mean is per stored value, not time-weighted")
    meter: Optional[str] = Field(None, description="Meter kind; the mean of meter readings means nothing, "
                                                   "use increase or /consumption")
    increase: Optional[float] = Field(None, description="Meters only: highest minus lowest reading in the range "
                                                        "(= consumption unless the meter was reset)")


class Summary(BaseModel):
    target: int
    connection: str
    start: float = Field(description="Unix time (s)")
    end: float = Field(description="Unix time (s)")
    variables: list[VariableSummary] = Field(description="Numeric variables with values in the range")
    without_values: list[str] = Field(description="Configured variables without numeric values in the range "
                                                  "(text, no data, or not written to this database)")


class StoredField(BaseModel):
    measurement: str
    variable: str = Field(description="Field name as stored (SQL column format: column name)")
    configured: bool = Field(description="False = deleted, renamed or written by an older configuration")
    count: Optional[int] = Field(None, description="Number of numeric values in the range (SQL only)")
    last: Optional[str] = Field(None, description="Last stored value, ISO 8601 UTC (InfluxDB, SQL row format)")
    text: bool = Field(False, description="Only text values, cannot be queried with /history")


class Stored(BaseModel):
    target: int
    connection: str
    start: float
    end: float
    fields: list[StoredField]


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
    """Zeitbereich der Anfrage in Unix-Sekunden; ohne Angabe endet er jetzt und ist default_span lang."""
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
    """Unix-Sekunden als ISO 8601 in UTC mit Millisekunden."""
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _history_targets():
    """Datenbanken, deren Typ Verlaufsabfragen kann."""
    tt = _ctx["target_types"]
    return [t for t in store.list_targets() if tt.get(t["type"]) and tt[t["type"]].supports_history]


def _pick_target(c: dict, target: Optional[int]) -> int:
    """Angegebene Datenbank prüfen, sonst die erste aktive nehmen, in die diese Verbindung schreibt."""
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
    """Variablen einer Verbindung zu den Namen aus der Anfrage; ein unbekannter Name ergibt 404 statt einer
    stillen Lücke."""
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
    """Measurement, unter dem die Variable gespeichert wird: eigenes, sonst das der Verbindung, sonst deren
    Name."""
    return v.get("measurement") or c.get("measurement") or c["name"]


def _conn_or_raw(ref: str, measurement: Optional[str]) -> tuple[dict, bool]:
    """Mit measurement darf die Verbindung auch nur noch in der Datenbank stehen (umbenannt/gelöscht)."""
    try:
        return _conn(ref), False
    except HTTPException:
        if not measurement:
            raise
        if not ref or len(ref) > 200:
            raise HTTPException(400, "Invalid connection name")
        return {"id": None, "name": ref, "targets": [], "measurement": measurement}, True


def stats_of(rows: list) -> Stats:
    """Gesamtwerte aus [[ts_ms, mittel, min, max, anzahl], …] je Raster (exakt bis auf Rundung)."""
    rows = [r for r in rows if len(r) >= 5 and r[4]]
    if not rows:
        return Stats(n=0)
    n = sum(r[4] for r in rows)
    lo = min(rows, key=lambda r: r[2])
    hi = max(rows, key=lambda r: r[3])
    mean = sum(r[1] * r[4] for r in rows) / n
    return Stats(n=n, min=lo[2], max=hi[3], mean=round(mean, 6), min_time=_iso(lo[0] / 1000), max_time=_iso(hi[0] / 1000))


# ---------- Endpunkte ----------
@router.get("/info", response_model=Info, summary="Version and current authentication")
def info(request: Request):
    u = request.state.user
    t = u.get("_token") or {}
    return Info(version=_ctx["version"], user=u["username"], role=u["role"],
                auth="token" if t else ("session" if request.cookies.get("dc_session") else "basic"),
                token_name=t.get("name"), token_scope=t.get("scope"), token_expires=t.get("expires"))


@router.get("/alarms", response_model=Alarms, summary="Active alarms and faults",
            description="Limit alarms and anomalies in state *Alarm*, disturbed connections/databases and databases that are almost full. "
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
                              variables=len(store.list_variables(c["id"])), record_status=store.records_status(c["id"]),
                              folder=c["folder"]))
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
                                enabled=bool(v["enabled"]), unit=unit_of(v), measurement=_meas(c, v), meter=m or None,
                                connection_status=store.is_status(v)))
    return out


def _values(conns, names=None, vid=None):
    """Aktuelle Werte aus den laufenden Verbindungen. Noch nie gelesene Variablen fehlen in der Liste."""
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


def db_usage(d: Optional[dict]) -> Optional[dict]:
    """Speicher und Schreiblast einer Datenbank aus targets.diagnostics() (auch für MCP)."""
    if not d or not d.get("usage"):
        return None
    return {**d["usage"], **{k: d.get(k) for k in ("rate_in_min", "rate_out_min", "busy_pct", "write_ms_avg",
                                                   "write_ms_max", "buffered", "buffer_pct", "buffer_mb",
                                                   "buffer_limit_mb", "buffer_disk_limited")}}


@router.get("/targets", response_model=list[Target], summary="List databases (without credentials)")
def targets_list():
    tt = _ctx["target_types"]
    st = {d["id"]: d for d in _ctx["targets_diag"]()}
    return [Target(id=t["id"], name=t["name"], type=t["type"], enabled=bool(t["enabled"]),
                   history=bool(tt.get(t["type"]) and tt[t["type"]].supports_history),
                   usage=db_usage(st.get(t["id"]))) for t in store.list_targets()]


_LOG_KIND = {v: k for k, v in eventlog.API_KIND.items()}
_LOG_LEVEL = {v: k for k, v in eventlog.API_LEVEL.items()}


class LogEntry(BaseModel):
    id: int
    start: float = Field(description="Unix time (s) the problem first occurred")
    last: float = Field(description="Unix time (s) of the last occurrence")
    end: Optional[float] = Field(None, description="Unix time (s) the problem ended, null = still active")
    time: str = Field(description="Same as last, ISO 8601 UTC")
    count: int = Field(description="Number of occurrences, e.g. failed read cycles")
    level: str = Field(description="error | warning | info")
    kind: str = Field(description="connection (also single variables) | database | program")
    source: str = Field(description="Name of the connection or database at that time, or program module")
    variable: Optional[str] = Field(None, description="Variable name, null if the whole connection is affected")
    message: str


class Log(BaseModel):
    total: int = Field(description="Matching entries without limit")
    entries: list[LogEntry] = Field(description="Most recent occurrence first")


def log_query(kind="", connection=None, variable="", level="", search="", start=None, end=None, active=False, limit=100) -> Log:
    """Dauerhaftes Log mit den englischen Bezeichnungen der Schnittstellen (auch für MCP)."""
    for val, known, name in ((kind, _LOG_KIND, "kind"), (level, _LOG_LEVEL, "level")):
        if val and val not in known:
            raise HTTPException(422, f"Invalid {name}: {val} (use {', '.join(known)})")
    if connection and kind not in ("", "connection"):
        raise HTTPException(422, "connection can only be combined with kind=connection")
    r = eventlog.LOG.query(kind="verbindung" if connection else _LOG_KIND.get(kind, ""),
                           source_id=_conn(connection)["id"] if connection else None, variable=variable or "",
                           level=_LOG_LEVEL.get(level, ""), q=search or "",
                           start=parse_time(start, None), end=parse_time(end, None), active=active, limit=limit)
    return Log(total=r["total"], entries=[
        LogEntry(id=e["id"], start=e["ts"], last=e["last"], end=e["ended"], time=_iso(e["last"]), count=e["count"],
                 level=eventlog.API_LEVEL[e["level"]], kind=eventlog.API_KIND[e["kind"]], source=e["source"], variable=e["variable"] or None,
                 message=e["msg"]) for e in r["entries"]])


@router.get("/log", response_model=Log, summary="Log of errors and warnings",
            description="Persistent log of connections, variables, databases and the program itself; survives restarts. A problem that "
                        "repeats every read cycle is one entry with start, last occurrence, end and count. Entries are kept for 90 days unless an admin changed it.")
def log_list(kind: str = Query("", description="connection | database | program (all if empty)"),
             connection: Optional[str] = Query(None, description="Connection id or name"),
             variable: str = Query("", description="Variable name"),
             level: str = Query("", description="error | warning | info (all if empty)"),
             search: str = Query("", max_length=200, description="Text in message, source or variable name"),
             start: Optional[str] = Query(None, description="Only entries that occurred at or after this time (Unix, ISO 8601, -24h …)"),
             end: Optional[str] = Query(None, description="Only entries that began at or before this time"),
             active: bool = Query(False, description="Only problems that are still active"),
             limit: int = Query(100, ge=1, le=1000)):
    return log_query(kind, connection, variable, level, search, start, end, active, limit)


class Migration(BaseModel):
    status: str = Field(description="none | running | stopped | done | error")
    pct: Optional[float] = Field(None, description="Progress in percent of the time range")
    source: Optional[int] = Field(None, description="Database id")
    target: Optional[int] = Field(None, description="Database id")
    position: Optional[str] = Field(None, description="Copied up to this time, ISO 8601 UTC")
    written: int = Field(0, description="Values written in this run")
    existing: int = Field(0, description="Values skipped because the target already had them")
    rejected: int = Field(0, description="Values the target database refused")
    error: Optional[str] = None


@router.get("/migration", response_model=Migration, summary="Copying old values between databases: state")
def migration_state():
    from . import migrate
    st = migrate.state()
    return Migration(position=_iso(st["pos"]) if "pos" in st else None,
                     **{k: st[k] for k in Migration.model_fields if k in st})


# Je Measurement eine Abfrage, weil Variablen einer Verbindung in verschiedenen Measurements liegen können.
@router.get("/history", dependencies=_LIMITED, response_model=History, summary="Historic values from a database",
            description="Mean per bucket (bucket = (end-start)/points). With agg=minmax also the real lowest/highest "
                        "value and count per bucket plus exact stats over the whole range. "
                        "Times: unix seconds/milliseconds, ISO 8601 (without zone = local time of the collector), "
                        "'now' or relative like -24h, -7d, -30m. Default: last 24 hours. "
                        "With measurement, connection and variable names are taken as stored in the database "
                        "(deleted or renamed variables, see /stored).")
async def history(connection: str = Query(description="Connection id or name"),
                  variable: list[str] = Query(description="Variable name(s), repeatable, max. 20"),
                  start: Optional[str] = Query(None, description="Default: end - 24h"),
                  end: Optional[str] = Query(None, description="Default: now"),
                  points: int = Query(800, ge=10, le=5000, description="Approx. number of points per variable"),
                  target: Optional[int] = Query(None, description="Database id (default: first database with history of this connection)"),
                  agg: str = Query("mean", pattern="^(mean|minmax)$", description="mean | minmax"),
                  measurement: Optional[str] = Query(None, max_length=200,
                                                     description="Query stored names directly in this measurement (see /stored)")):
    if len(variable) > 20:
        raise HTTPException(400, "Max. 20 variables per request")
    c, raw = _conn_or_raw(connection, measurement)
    tid = _pick_target(c, target)
    s, e = _range(start, end, 86400)
    unit_of = _ctx["unit_of"]
    by_meas: dict[str, list[tuple[str, str]]] = {}
    if measurement:
        known = {v["name"]: v for v in store.list_variables(c["id"])} if not raw else {}
        if not variable:
            raise HTTPException(400, "Pass at least one ?variable=")
        for n in variable:
            if not n or len(n) > 200:
                raise HTTPException(400, "Invalid variable name")
            by_meas.setdefault(measurement, []).append((n, unit_of(known[n]) if n in known else ""))
    else:
        for v in _vars(c, variable):
            by_meas.setdefault(_meas(c, v), []).append((v["name"], unit_of(v)))
    series, bucket = {}, 1
    minmax = agg == "minmax"
    for meas, group in by_meas.items():
        names = [n for n, _ in group]
        if minmax:
            data, bucket = await _ctx["history"](tid, c["name"], meas, names, s, e, points, agg="stats")
        else:
            data, bucket = await _ctx["history"](tid, c["name"], meas, names, s, e, points)
        for n, unit in group:
            pts = data.get(n, [])
            series[n] = Series(unit=unit, points=pts, stats=stats_of(pts) if minmax else None)
    return History(target=tid, connection=c["name"], start=s, end=e, bucket_s=bucket, series=series)


# Obergrenze für /summary, damit eine einzelne Anfrage die Datenbank nicht zu lange beschäftigt
SUMMARY_MAX = 200


@router.get("/summary", dependencies=_LIMITED, response_model=Summary, summary="Overview of all variables of a connection",
            description="Exact min/max/mean/count per variable over the time range, for all configured variables "
                        "(also disabled ones, max. 200) in one request. Default: last 7 days.")
async def summary(connection: str = Query(description="Connection id or name"),
                  start: Optional[str] = Query(None, description="Default: end - 7 days"),
                  end: Optional[str] = Query(None, description="Default: now"),
                  target: Optional[int] = Query(None, description="Database id (default: first database with history)")):
    c = _conn(connection)
    tid = _pick_target(c, target)
    s, e = _range(start, end, 7 * 86400)
    vs = store.list_variables(c["id"])
    if len(vs) > SUMMARY_MAX:
        raise HTTPException(400, f"Connection has {len(vs)} variables, max. {SUMMARY_MAX} – use /history")
    unit_of = _ctx["unit_of"]
    by_meas: dict[str, list[dict]] = {}
    for v in vs:
        by_meas.setdefault(_meas(c, v), []).append(v)
    out, empty = [], []
    for meas, group in by_meas.items():
        for i in range(0, len(group), 50):       # Abfragen klein halten (Flux-Filter, SQL IN-Liste)
            part = group[i:i + 50]
            data = await _ctx["extremes"](tid, c["name"], meas, [v["name"] for v in part], s, e)
            for v in part:
                x = data.get(v["name"])
                st = Stats(n=x["n"], min=x["min"], max=x["max"],
                           mean=round(x["mean"], 6) if x.get("mean") is not None else None,
                           min_time=_iso(x["min_ms"] / 1000) if x.get("min_ms") is not None else None,
                           max_time=_iso(x["max_ms"] / 1000) if x.get("max_ms") is not None else None) if x else Stats(n=0)
                if st.n:
                    from . import meter as meter_mod
                    from .collector import write_policy
                    m = v.get("meter") or {}
                    is_meter = meter_mod.active(m)
                    out.append(VariableSummary(
                        variable=v["name"], measurement=meas, unit=unit_of(v), enabled=bool(v.get("enabled", True)),
                        stats=st, on_change=write_policy(c, v)[0], meter=m.get("kind") if is_meter else None,
                        increase=round(st.max - st.min, 6) if is_meter and st.max is not None else None))
                else:
                    empty.append(v["name"])
    return Summary(target=tid, connection=c["name"], start=s, end=e, variables=out, without_values=empty)


# Zeigt auch Felder, zu denen es keine Variable mehr gibt. Der Abgleich mit der Konfiguration läuft über
# Measurement und Name, bei SQL im Spaltenformat zusätzlich über den Spaltennamen.
@router.get("/stored", dependencies=_LIMITED, response_model=Stored, summary="Variables stored in a database for a connection",
            description="What is actually in the database for this connection, including deleted or renamed "
                        "variables (configured=false). Query those with /history?measurement=…. "
                        "Default: last 365 days. For a connection that no longer exists pass its old name and measurement.")
async def stored(connection: str = Query(description="Connection id or name (or old name with measurement)"),
                 start: Optional[str] = Query(None, description="Default: end - 365 days"),
                 end: Optional[str] = Query(None, description="Default: now"),
                 target: Optional[int] = Query(None, description="Database id (default: first database with history)"),
                 measurement: Optional[str] = Query(None, max_length=200, description="Additional measurement to search")):
    c, raw = _conn_or_raw(connection, measurement)
    tid = _pick_target(c, target)
    s, e = _range(start, end, 365 * 86400)
    known: dict[tuple[str, str], dict] = {}
    if not raw:
        for v in store.list_variables(c["id"]):
            known[(_meas(c, v), v["name"])] = v
    meas = sorted({m for m, _ in known} | {c.get("measurement") or c["name"]} | ({measurement} if measurement else set()))
    rows = await _ctx["stored_fields"](tid, c["name"], meas[:50], s, e)
    from .targets import SqlTarget
    cols = {(m, SqlTarget.col_for(n)) for m, n in known}     # SQL-Spaltenformat speichert Spaltennamen
    out = []
    for r in rows[:5000]:
        out.append(StoredField(measurement=r["measurement"], variable=r["field"],
                               configured=(r["measurement"], r["field"]) in known or (r["measurement"], r["field"]) in cols,
                               count=r.get("count"), last=_iso(r["last_ms"] / 1000) if r.get("last_ms") else None,
                               text=bool(r.get("text"))))
    return Stored(target=tid, connection=c["name"], start=s, end=e, fields=out)


@router.get("/consumption", dependencies=_LIMITED, response_model=Consumption, summary="Consumption per period from meter readings",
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
