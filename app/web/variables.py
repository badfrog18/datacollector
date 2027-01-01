"""Variablen einer Verbindung: einzeln, gemeinsam ändern, CSV-Import/-Export, ETS-Import und Adressprüfung.

Nach jeder Änderung wird die Verbindung neu gestartet, falls sie läuft, damit der Lese-Thread die neue Liste bekommt.
"""
from __future__ import annotations

import csv
import io
import logging
import re
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field as PField

from .. import diag, meter as meter_mod, secretutil, store, units
from ..collector import check_variables, manager
from ..plugins import REGISTRY
from . import common, dbquery

log = logging.getLogger("datacollector")

router = APIRouter()

MAX_BULK = 20_000   # Variablen je Aufruf


class MeterIn(BaseModel):
    """Zähler-Einstellungen einer Variable (leere Art = kein Zähler)."""
    kind: str = PField("", pattern=r"^(|strom_bezug|strom_einspeisung|wasser|gas|waerme|sonstige)$")
    unit: str = PField("", max_length=12, pattern=r"^[^<>&\"']*$")
    rollover: float = PField(0, ge=0, le=1e18)          # Überlauf bei (0 = keiner)
    max_per_h: float = PField(0, ge=0, le=1e12)         # max. plausibler Verbrauch je Stunde (0 = keine Prüfung)
    ignore_zero: bool = True
    stichtag: str = PField("01-01", pattern=r"^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$")


class VariableIn(BaseModel):
    name: str
    enabled: bool = True
    measurement: str = ""
    tags: dict[str, str] = {}
    scale: float = PField(1, allow_inf_nan=False, ge=-1e15, le=1e15)
    offset: float = PField(0, allow_inf_nan=False, ge=-1e15, le=1e15)
    params: dict[str, Any] = {}
    write: dict[str, Any] = {}   # leer = wie Verbindung
    meter: MeterIn = MeterIn()
    unit: str = PField("", max_length=units.MAX_LEN, pattern=units.PATTERN)   # W, kWh, °C … (seit v0.24)
    interval_s: float = PField(0, ge=0, le=store.MAX_INTERVAL_S)   # 0 = wie Verbindung (seit v0.28)


def var_data(v: VariableIn, update: bool = False) -> dict:
    """Variable speichern: Einheit und Zähler-Einheit gleich halten.

    Ältere Oberflächen/Skripte kennen „unit“ nicht und schicken die Einheit nur beim Zähler mit."""
    data = v.model_dump()
    if "unit" not in v.model_fields_set:
        if "meter" in v.model_fields_set and v.meter.unit:
            data["unit"] = v.meter.unit
        elif update:
            data.pop("unit")
    if "unit" in data:
        data["unit"] = data["unit"].strip()
    if update and "write" not in v.model_fields_set:
        data.pop("write")  # ältere Oberflächen/Skripte: Schreibmodus nicht überschreiben
    if update and "meter" not in v.model_fields_set:
        data.pop("meter")
    if update and "interval_s" not in v.model_fields_set:
        data.pop("interval_s")  # ältere Oberflächen/Skripte: eigenes Intervall nicht zurücksetzen
    if "meter" in data and "unit" in data:
        data["meter"]["unit"] = data["unit"] if data["meter"].get("kind") else ""
    return data


#: Was sich an der Variable für den Verbindungsstatus ändern lässt. Alles andere hätte dort keine Wirkung.
STATUS_KEYS = ("name", "enabled", "measurement", "tags", "unit")


def check_var(conn_type: str, params: dict, write: dict | None = None):
    """Plugin-eigene Prüfung der Variablen-Parameter (z. B. Formel-Syntax), dazu die Aufzeichnungs-Bedingung."""
    cls = REGISTRY.get(conn_type)
    if secretutil.has_masked(params):   # Platzhalter ohne gespeicherten Wert, z. B. beim Kopieren einer Variable
        raise ValueError("Bitte die Zugangsdaten in den Parametern der Variable neu eingeben")
    if cls:
        cls.validate_variable(params or {})
    common.check_write(write)


class AddrCheck(BaseModel):
    params: list[dict[str, Any]] = PField([], max_length=200)


@router.post("/api/connections/{cid}/check-addresses")
async def check_addresses(cid: int, b: AddrCheck, request: Request):
    """Adressen vor dem Speichern gegen das Gerät prüfen (bisher S7CommPlus). checked=false: Typ kann nicht prüfen
    oder Gerät nicht erreichbar – die Oberfläche speichert dann ohne Rückfrage."""
    c = common.conn_or_404(cid)
    common.sql_guard(request, c["type"])
    if not b.params:
        return {"checked": False, "errors": {}}
    if any(len(str(p.get("address") or "")) > 500 for p in b.params):
        raise HTTPException(400, "Adresse zu lang (max. 500 Zeichen)")
    try:
        r = await common.run_probe(check_variables, c, b.params)
    except Exception as e:  # noqa: BLE001
        return {"checked": False, "errors": {}, "error": diag.redact(f"{type(e).__name__}: {e}")[:300]}
    return {"checked": r is not None, "errors": {str(i): diag.redact(str(m))[:300] for i, m in (r or {}).items()}}


@router.post("/api/connections/{cid}/variables")
def create_var(cid: int, v: VariableIn, request: Request):
    """Variable anlegen."""
    ctype = common.conn_or_404(cid)["type"]
    common.sql_guard(request, ctype)
    try:
        check_var(ctype, v.params, v.write)
        vid = store.create_variable(cid, var_data(v))
    except Exception as e:
        raise HTTPException(400, str(e))
    manager.restart_if_running(cid)
    return {"id": vid}


@router.post("/api/connections/{cid}/variables/bulk")
def create_vars_bulk(cid: int, items: Annotated[list[VariableIn], PField(max_length=MAX_BULK)], request: Request):
    """Mehrere Variablen anlegen (z. B. aus der Suche). Fehlerhafte werden übersprungen und gemeldet."""
    ctype = common.conn_or_404(cid)["type"]
    common.sql_guard(request, ctype)
    created, skipped = 0, []
    for v in items:
        try:
            check_var(ctype, v.params, v.write)
            store.create_variable(cid, var_data(v))
            created += 1
        except Exception:
            skipped.append(v.name)
    manager.restart_if_running(cid)
    return {"created": created, "skipped": skipped}


@router.put("/api/variables/{vid}")
def update_var(vid: int, v: VariableIn, request: Request):
    """Variable ändern."""
    old = store.get_variable(vid)
    if not old:
        raise HTTPException(404)
    ctype = common.conn_or_404(old["connection_id"])["type"]
    common.sql_guard(request, ctype)
    try:
        status = store.is_status(old)
        if not status:
            v.params = secretutil.merge_var(v.params, old["params"])
            check_var(ctype, v.params, v.write)
        data = var_data(v, update=True)
        if status:
            data = {k: x for k, x in data.items() if k in STATUS_KEYS}
        if "unit" in data and "meter" not in data and (old.get("meter") or {}).get("kind"):
            data["meter"] = {**old["meter"], "unit": data["unit"]}   # Zähler-Einheit mitziehen
        store.update_variable(vid, data)
    except Exception as e:
        raise HTTPException(400, str(e))
    manager.restart_if_running(old["connection_id"])
    return {"ok": True}


@router.post("/api/variables/{vid}/meter-reset")
def meter_reset(vid: int, request: Request):
    """Bereinigung des Zählers neu beginnen: nächster Wert gilt wieder 1:1 (z. B. nach falscher Erkennung)."""
    v = store.get_variable(vid)
    if not v:
        raise HTTPException(404)
    common.sql_guard(request, common.conn_or_404(v["connection_id"])["type"])
    manager.stop(v["connection_id"]) if v["connection_id"] in manager.workers else None
    was = v["connection_id"]
    meter_mod.reset(vid)
    if store.get_connection(was) and store.get_connection(was).get("enabled"):
        manager.start(was)
    return {"ok": True}


class BulkUpdate(BaseModel):
    ids: list[int] = PField(max_length=MAX_BULK)
    set: dict[str, Any] = {}      # enabled, scale, offset, measurement, tags, write, params (teilweise), interval_s
    delete: bool = False


@router.post("/api/connections/{cid}/variables/bulk-update")
def bulk_update_vars(cid: int, b: BulkUpdate, request: Request):
    """Mehrere Variablen gemeinsam ändern oder löschen. Nur mitgeschickte Schlüssel in „set“ werden geändert."""
    c_type = common.conn_or_404(cid)["type"]
    common.sql_guard(request, c_type)
    own = {v["id"]: v for v in store.list_variables(cid)}
    ids = [i for i in dict.fromkeys(b.ids) if i in own]
    try:
        unit_set = units.clean(b.set["unit"]) if "unit" in b.set and not b.delete else ""
    except ValueError as e:
        raise HTTPException(400, str(e))
    iv_set = None
    if "interval_s" in b.set and not b.delete and b.set["interval_s"] not in (None, ""):
        try:
            iv_set = float(b.set["interval_s"])
        except (TypeError, ValueError):
            raise HTTPException(400, "Abfrageintervall: Zahl erwartet")
        if not 0 <= iv_set <= store.MAX_INTERVAL_S:
            raise HTTPException(400, "Abfrageintervall: 0 (wie Verbindung) bis 604800 s")
    bulk_vals = {}
    try:
        if not b.delete:
            common.check_write(b.set.get("write"))
            common.check_write(b.set.get("write_patch"), patch=True)
            for k in ("scale", "offset"):
                if k in b.set:
                    bulk_vals[k] = store.finite_num(b.set[k], {"scale": "Faktor", "offset": "Offset"}[k])
            if "enabled" in b.set:
                bulk_vals["enabled"] = bool(b.set["enabled"])
            if "measurement" in b.set:
                m = b.set["measurement"]
                if m is not None and not isinstance(m, str):
                    raise ValueError("Measurement: Text erwartet")
                bulk_vals["measurement"] = (m or "")[:200]
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not b.delete and b.set.get("params"):  # erst alle prüfen, damit nicht nur ein Teil geändert wird
        for vid in ids:
            if store.is_status(own[vid]):
                continue
            try:
                own[vid]["neu"] = {**(own[vid].get("params") or {}), **secretutil.merge_var(b.set["params"], own[vid].get("params"))}
                check_var(c_type, own[vid]["neu"])
            except ValueError as e:
                raise HTTPException(400, f"{own[vid]['name']}: {e}")
    for vid in ids:
        if b.delete:
            store.delete_variable(vid)
            continue
        v, s_ = own[vid], b.set
        data = {}
        for k in ("enabled", "scale", "offset", "measurement"):
            if k in s_:
                data[k] = bulk_vals[k]
        if "unit" in s_:
            data["unit"] = unit_set
            if (v.get("meter") or {}).get("kind"):
                data["meter"] = {**v["meter"], "unit": unit_set}
        if "tags" in s_:
            data["tags"] = {**(v.get("tags") or {}), **(s_["tags"] or {})} if s_.get("tags_merge") else (s_["tags"] or {})
        if iv_set is not None:
            data["interval_s"] = iv_set
        if "write" in s_:
            data["write"] = s_["write"] or {}
        if s_.get("write_patch"):  # einzelne Schreib-Einstellungen ändern, Rest behalten (None = entfernen)
            w = dict(v.get("write") or {})
            for k, x in s_["write_patch"].items():
                if x is None:
                    w.pop(k, None)
                else:
                    w[k] = x
            data["write"] = w
        if s_.get("params"):
            data["params"] = v.get("neu")
        if store.is_status(v):
            data = {k: x for k, x in data.items() if k in STATUS_KEYS}
        if data:
            store.update_variable(vid, data)
    manager.restart_if_running(cid)
    return {"changed": len(ids)}


CSV_BASE = ["name", "enabled", "scale", "offset", "measurement", "tags", "schreiben", "totzone", "spaetestens_s", "einheit",
            "intervall_s", "bedingung"]


@router.post("/api/connections/{cid}/ets-import")
async def ets_import(cid: int, request: Request, filename: str = ""):
    """ETS-Projekt (.knxproj) oder Gruppenadressen-Export (XML/CSV) lesen -> Auswahlliste (es wird nichts gespeichert)."""
    from ..plugins import _ets
    from ..plugins.knx import ets_items
    c = common.conn_or_404(cid)
    if c["type"] != "knx":
        raise HTTPException(400, "ETS-Import nur bei KNX-Verbindungen")
    if int(request.headers.get("content-length") or 0) > _ets.MAX_UPLOAD:
        raise HTTPException(413, "Datei zu groß (max. 60 MB)")
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > _ets.MAX_UPLOAD:
            raise HTTPException(413, "Datei zu groß (max. 60 MB)")
    pw = request.headers.get("x-ets-password", "")
    try:
        entries = await common.run_probe(_ets.parse, bytes(raw), filename[:200], pw)
    except _ets.PasswordNeeded as e:
        return {"ok": False, "password_needed": True, "error": str(e)}
    except _ets.EtsError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:
        log.warning("ETS-Import fehlgeschlagen: %s", e)
        return {"ok": False, "error": "Datei konnte nicht gelesen werden"}
    if not entries:
        return {"ok": False, "error": "Keine Gruppenadressen in der Datei gefunden"}
    return {"ok": True, "items": units.fill(ets_items(entries))}


# Zellen, die ein Tabellenprogramm als Formel ausführen würde (Zahlen mit Vorzeichen sind keine). Der Export stellt ein
# Hochkomma davor, der Import entfernt es wieder.
_CSV_FORMULA = re.compile(r"'*[=+\-@\t\r]")
_CSV_NUMBER = re.compile(r"[+-]?[\d.,]+([eE][+-]?\d+)?")


def _csv_cell(x):
    """Zelle für den Export, ohne Wirkung als Formel."""
    s = str(x)
    return "'" + s if _CSV_FORMULA.match(s) and not _CSV_NUMBER.fullmatch(s) else x


def _csv_text(x):
    """Zelle aus dem Import, ohne das Hochkomma aus _csv_cell()."""
    return x[1:] if isinstance(x, str) and x[:1] == "'" and _CSV_FORMULA.match(x) else x


@router.get("/api/connections/{cid}/variables.csv")
def export_vars_csv(cid: int):
    """Variablen als CSV für Excel: Semikolon, Dezimalkomma und BOM, damit Umlaute stimmen."""
    c = common.conn_or_404(cid)
    keys = [f.key for f in REGISTRY[c["type"]].variable_fields] if c["type"] in REGISTRY else []
    variables = store.device_variables(store.list_variables(cid))   # der Verbindungsstatus hat keine Adresse
    for v in variables:  # Parameter, die das Plugin (nicht mehr) kennt, trotzdem mitnehmen
        keys += [k for k in v["params"] if k not in keys]
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow([_csv_cell(k) for k in CSV_BASE + keys])
    for v in variables:
        wr = v.get("write") or {}
        w.writerow([_csv_cell(x) for x in [v["name"], 1 if v["enabled"] else 0, str(v["scale"]).replace(".", ","), str(v["offset"]).replace(".", ","),
                    v["measurement"], ",".join(f"{k}={x}" for k, x in (v.get("tags") or {}).items()),
                    {"immer": "immer", "aenderung": "aenderung"}.get(wr.get("mode"), ""),
                    str(wr.get("deadband", "")).replace(".", ","), wr.get("heartbeat_s", ""), dbquery.unit_of(v),
                    str(v.get("interval_s") or "").replace(".", ","), wr.get("condition", "")]
                   + [secretutil.mask_text(v["params"].get(k, "")) for k in keys]])
    name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in c["name"])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="variablen_{name}.csv"'})


def _num(x, default=None):
    """Zahl aus der CSV, mit Komma oder Punkt; leer ergibt den Vorgabewert."""
    x = str(x if x is not None else "").strip().replace(",", ".")
    if x == "":
        return default
    return float(x)


@router.post("/api/connections/{cid}/variables.csv")
async def import_vars_csv(cid: int, request: Request):
    """CSV einlesen: vorhandene Variablen (gleicher Name) ändern, neue anlegen. Fehler werden je Zeile gemeldet."""
    c = common.conn_or_404(cid)
    common.sql_guard(request, c["type"])
    raw = await request.body()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(413, "CSV-Datei zu groß (max. 5 MB)")
    text = raw.decode("utf-8-sig", "replace")
    if not text.strip():
        raise HTTPException(400, "Leere Datei")
    dialect = ";" if text.split("\n", 1)[0].count(";") >= text.split("\n", 1)[0].count(",") else ","
    rows = list(csv.DictReader(io.StringIO(text), delimiter=dialect))
    if not rows or "name" not in rows[0]:
        raise HTTPException(400, "Spalte 'name' fehlt (erste Zeile = Spaltennamen, Trennzeichen ; oder ,)")
    fields = {f.key: f for f in REGISTRY[c["type"]].variable_fields} if c["type"] in REGISTRY else {}
    existing = {v["name"]: v for v in store.device_variables(store.list_variables(cid))}
    created = updated = 0
    errors = []
    for n, r in enumerate(rows, start=2):
        r = {_csv_text(k): _csv_text(x) for k, x in r.items()}
        name = (r.get("name") or "").strip()
        if not name:
            continue
        try:
            params = {}
            for k, val in r.items():
                if k in CSV_BASE or k is None:
                    continue
                val = (val or "").strip()
                if val == "":
                    continue
                f = fields.get(k)
                params[k] = _num(val) if f is not None and f.type == "number" else val
                if isinstance(params[k], float) and params[k].is_integer():
                    params[k] = int(params[k])
            tags = {}
            for part in (r.get("tags") or "").split(","):
                if "=" in part:
                    a, b_ = part.split("=", 1)
                    tags[a.strip()] = b_.strip()
            wr = {}
            mode = (r.get("schreiben") or "").strip().lower()
            if mode in ("immer", "aenderung", "änderung"):
                wr["mode"] = "aenderung" if mode != "immer" else "immer"
            if _num(r.get("totzone")) is not None:
                wr["deadband"] = _num(r.get("totzone"))
            if _num(r.get("spaetestens_s")) is not None:
                wr["heartbeat_s"] = _num(r.get("spaetestens_s"))
            if "bedingung" in r:   # ältere CSV-Dateien ohne Spalte: Bedingung nicht anfassen
                if (r.get("bedingung") or "").strip():
                    wr["condition"] = r["bedingung"].strip()
            elif ((existing.get(name) or {}).get("write") or {}).get("condition"):
                wr["condition"] = existing[name]["write"]["condition"]
            common.check_write(wr)
            missing = [f.label for f in fields.values() if f.required and f.key not in params]
            if missing:
                raise ValueError("fehlt: " + ", ".join(missing))
            params = secretutil.merge_var(params, (existing.get(name) or {}).get("params"))
            check_var(c["type"], params)
            data = {"name": name, "enabled": str(r.get("enabled", "1")).strip().lower() not in ("0", "nein", "false", "no"),
                    "scale": _num(r.get("scale"), 1.0), "offset": _num(r.get("offset"), 0.0),
                    "measurement": (r.get("measurement") or "").strip(), "tags": tags, "params": params, "write": wr}
            if "einheit" in r:   # ältere CSV-Dateien ohne Spalte: Einheit nicht anfassen
                data["unit"] = units.clean(r.get("einheit"))
                old_m = (existing.get(name) or {}).get("meter") or {}
                if old_m.get("kind"):
                    data["meter"] = {**old_m, "unit": data["unit"]}
            if "intervall_s" in r:   # ältere CSV-Dateien ohne Spalte: Intervall nicht anfassen
                iv = _num(r.get("intervall_s"), 0.0)
                if not 0 <= iv <= store.MAX_INTERVAL_S:
                    raise ValueError("intervall_s: 0 (wie Verbindung) bis 604800 s")
                data["interval_s"] = iv
            if name in existing:
                store.update_variable(existing[name]["id"], data)
                updated += 1
            else:
                store.create_variable(cid, data)
                created += 1
        except Exception as e:
            errors.append(f"Zeile {n} ({name}): {e}")
    manager.restart_if_running(cid)
    return {"created": created, "updated": updated, "errors": errors[:50]}


@router.delete("/api/variables/{vid}")
def delete_var(vid: int, request: Request):
    """Variable löschen. Die Messwerte in den Datenbanken bleiben."""
    old = store.get_variable(vid)
    if old:
        common.sql_guard(request, common.conn_or_404(old["connection_id"])["type"])
        store.delete_variable(vid)
        manager.restart_if_running(old["connection_id"])
    return {"ok": True}
