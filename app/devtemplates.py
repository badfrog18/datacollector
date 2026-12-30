"""Eigene Gerätevorlagen: aus einer Verbindung speichern, als JSON exportieren/importieren und anwenden.

Eine Vorlage beschreibt nur die Variablen eines Geräts (Adressen, Datentyp, Byte-Reihenfolge, Faktor, Offset,
Einheit, Zähler, Schreibmodus) – nie Verbindungsdaten wie IP, Benutzer oder Passwörter.
Modbus-Adressen werden 0-basiert (Protokoll-Adresse) gespeichert, wie bei den eingebauten Vorlagen,
und beim Anwenden an die Adressierung der Ziel-Verbindung angepasst.

Dateiformat (JSON, UTF-8):
    {"format": "datacollector-template", "version": 1, "name": "...", "type": "modbus_tcp",
     "description": "...", "variables": [{"name": "...", "label": "...", "params": {...}, "scale": 1,
     "offset": 0, "unit": "W", "meter": {...}, "write": {...},
     "interval_s": 60}]}   (interval_s optional, 0/fehlt = wie Verbindung)

Import ist rein datengetrieben (json.loads, keine Code-Ausführung) und prüft jeden Wert gegen das
Variablen-Schema des Plugins. Passwort-Felder und unbekannte Parameter werden verworfen.
"""
from __future__ import annotations

import json
import math
import re
import secrets
import threading
import time

from . import condition, store, units
from .plugins import REGISTRY

FORMAT = "datacollector-template"
VERSION = 1
KEY = "device_templates"
PREFIX = "Eigene: "            # so erscheinen eigene Vorlagen in der Modbus-Auswahl „Gerätevorlage“
MAX_BYTES = 1024 * 1024        # Importdatei höchstens 1 MB
MAX_VARS = 2000
MAX_TEMPLATES = 200
MAX_TOTAL = 20 * 1048576         # alle Vorlagen zusammen
MAX_STR = 1000                 # einzelner Parameterwert
NAME_MAX, DESC_MAX, LABEL_MAX, VNAME_MAX = 100, 1000, 200, 128
#: Typen, deren Variablen untereinander austauschbar sind
FAMILY = {"modbus_tcp": "modbus", "modbus_rtu": "modbus"}
MODBUS_ADDR_KEYS = ("address", "sf_address")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_VNAME = re.compile(r"^[\w.\[\]-]+$")
_SECRET_KEY = re.compile(r"pass|token|secret|keyring|credential", re.I)
_METER_KINDS = {"", "strom_bezug", "strom_einspeisung", "wasser", "gas", "waerme", "sonstige"}
_lock = threading.Lock()


class TemplateError(ValueError):
    """Vorlage ungültig; der Text nennt die Stelle und wird angezeigt."""

    pass


def family(type_id: str) -> str:
    """Gruppe austauschbarer Verbindungstypen: Eine Vorlage für Modbus TCP passt auch zu Modbus RTU."""
    return FAMILY.get(type_id, type_id)


def _is_modbus(type_id: str) -> bool:
    return family(type_id) == "modbus"


def allowed_type(type_id: str) -> bool:
    """SQL-Quellen sind ausgenommen: ihre „Variablen“ sind beliebige SQL-Abfragen (nur Admin)."""
    from .plugins._sql import SqlPlugin
    cls = REGISTRY.get(type_id)
    return bool(cls) and not issubclass(cls, SqlPlugin)


# ---------- Prüfung ----------
def _text(x, what: str, maxlen: int, required: bool = False) -> str:
    if x is None:
        x = ""
    if not isinstance(x, str):
        raise TemplateError(f"{what}: Text erwartet")
    x = x.strip()
    if required and not x:
        raise TemplateError(f"{what} fehlt")
    if len(x) > maxlen:
        raise TemplateError(f"{what} zu lang (max. {maxlen} Zeichen)")
    if _CTRL.search(x.replace("\n", "").replace("\t", "")):
        raise TemplateError(f"{what} enthält Steuerzeichen")
    return x


def _num(x, what: str, lo=-1e18, hi=1e18) -> float:
    """Zahl im erlaubten Bereich, sonst TemplateError. Ganze Werte bleiben ganz (10 statt 10.0)."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise TemplateError(f"{what}: Zahl erwartet")
    if not math.isfinite(x) or not lo <= x <= hi:
        raise TemplateError(f"{what}: Wert außerhalb des Bereichs")
    if isinstance(x, float) and x.is_integer() and abs(x) < 1e15:
        return int(x)
    return x


def _params(type_id: str, raw, where: str, dropped: set) -> dict:
    """Variablen-Einstellungen gegen die Felder des Plugins prüfen. Unbekannte Felder und alles, was nach
    Zugangsdaten aussieht, fällt weg und landet in dropped, damit Vorlagen gefahrlos weitergegeben werden
    können."""
    if not isinstance(raw, dict):
        raise TemplateError(f"{where}: params muss ein Objekt sein")
    fields = {f.key: f for f in REGISTRY[type_id].variable_fields}
    out = {}
    for k, v in raw.items():
        f = fields.get(k)
        if f is None or f.type == "password" or _SECRET_KEY.search(k):
            dropped.add(k)
            continue
        if v is None or v == "":
            continue
        if f.type == "number":
            if isinstance(v, str):
                try:
                    v = float(v.strip().replace(",", "."))
                except ValueError:
                    raise TemplateError(f"{where}: {k} ist keine Zahl")
            v = _num(v, f"{where}: {k}")
            if isinstance(v, float) and v.is_integer():
                v = int(v)
        elif f.type == "bool":
            if not isinstance(v, bool):
                raise TemplateError(f"{where}: {k} muss true/false sein")
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            v = str(_num(v, f"{where}: {k}"))
        else:
            v = _text(v, f"{where}: {k}", MAX_STR)
            if f.type == "select" and f.options and v not in f.options:
                raise TemplateError(f"{where}: {k} = „{v}“ ist nicht erlaubt")
        out[k] = v
    if _is_modbus(type_id):
        for k in MODBUS_ADDR_KEYS:
            if k in out and not (isinstance(out[k], int) and 0 <= out[k] <= 0xFFFF):
                raise TemplateError(f"{where}: {k} muss 0 … 65535 sein (0-basiert)")
    missing = [f.label for f in fields.values() if f.required and f.key not in out]
    if missing:
        raise TemplateError(f"{where}: fehlt {', '.join(missing)}")
    try:
        REGISTRY[type_id].validate_variable(dict(out))
    except Exception as e:
        raise TemplateError(f"{where}: {e}")
    return out


def _meter(raw, where: str) -> dict:
    """Zähler-Einstellungen prüfen, leer wenn die Variable kein Zähler ist."""
    if raw in (None, {}):
        return {}
    if not isinstance(raw, dict):
        raise TemplateError(f"{where}: meter muss ein Objekt sein")
    kind = raw.get("kind", "")
    if kind not in _METER_KINDS:
        raise TemplateError(f"{where}: Zählerart „{kind}“ unbekannt")
    if not kind:
        return {}
    out = {"kind": kind, "unit": units.clean(raw.get("unit", ""))[:12],
           "rollover": _num(raw.get("rollover", 0), f"{where}: rollover", 0),
           "max_per_h": _num(raw.get("max_per_h", 0), f"{where}: max_per_h", 0, 1e12),
           "ignore_zero": bool(raw.get("ignore_zero", True))}
    st = raw.get("stichtag", "01-01")
    if not isinstance(st, str) or not re.fullmatch(r"(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])", st):
        raise TemplateError(f"{where}: Stichtag MM-TT erwartet")
    out["stichtag"] = st
    return out


def _write(raw, where: str) -> dict:
    """Schreibregeln (nur bei Änderung, Totband, Bedingung) prüfen."""
    if raw in (None, {}):
        return {}
    if not isinstance(raw, dict):
        raise TemplateError(f"{where}: write muss ein Objekt sein")
    out = {}
    if raw.get("mode") not in (None, ""):
        if raw["mode"] not in ("immer", "aenderung"):
            raise TemplateError(f"{where}: Schreibmodus unbekannt")
        out["mode"] = raw["mode"]
    if raw.get("deadband") is not None:
        out["deadband"] = _num(raw["deadband"], f"{where}: deadband", 0)
    if raw.get("heartbeat_s") is not None:
        out["heartbeat_s"] = _num(raw["heartbeat_s"], f"{where}: heartbeat_s", 0, 10 ** 7)
    if raw.get("condition") not in (None, ""):
        if not isinstance(raw["condition"], str):
            raise TemplateError(f"{where}: condition muss Text sein")
        try:
            condition.validate(raw["condition"])
        except ValueError as e:
            raise TemplateError(f"{where}: Bedingung: {e}") from None
        out["condition"] = raw["condition"].strip()
    return out


def validate(obj) -> tuple[dict, list[str]]:
    """Vorlage prüfen und normalisieren. Rückgabe (vorlage, hinweise). Fehler -> TemplateError."""
    if not isinstance(obj, dict):
        raise TemplateError("Keine Gerätevorlage (JSON-Objekt erwartet)")
    if obj.get("format") != FORMAT:
        raise TemplateError("Keine Datencollector-Gerätevorlage (Feld „format“ fehlt oder falsch)")
    ver = obj.get("version")
    if not isinstance(ver, int) or isinstance(ver, bool) or ver < 1:
        raise TemplateError("Feld „version“ fehlt")
    if ver > VERSION:
        raise TemplateError(f"Vorlage ist für eine neuere Version des Datencollectors (Format {ver})")
    type_id = obj.get("type")
    if not isinstance(type_id, str) or type_id not in REGISTRY:
        raise TemplateError(f"Unbekannter Verbindungstyp {str(type_id)[:40]}")
    if not allowed_type(type_id):
        raise TemplateError("Für SQL-Abfragen als Quelle gibt es keine Vorlagen")
    tpl = {"format": FORMAT, "version": VERSION, "type": type_id,
           "name": _text(obj.get("name"), "Name", NAME_MAX, True).replace("\n", " "),
           "description": _text(obj.get("description"), "Beschreibung", DESC_MAX)}
    vars_ = obj.get("variables")
    if not isinstance(vars_, list) or not vars_:
        raise TemplateError("Vorlage enthält keine Variablen")
    if len(vars_) > MAX_VARS:
        raise TemplateError(f"Zu viele Variablen (max. {MAX_VARS})")
    dropped, out, seen = set(), [], set()
    for n, v in enumerate(vars_, start=1):
        if not isinstance(v, dict):
            raise TemplateError(f"Variable {n}: Objekt erwartet")
        name = _text(v.get("name"), f"Variable {n}: Name", VNAME_MAX, True)
        if not _VNAME.match(name):
            raise TemplateError(f"Variable {n}: Name „{name[:40]}“ enthält unzulässige Zeichen")
        if name in seen:
            raise TemplateError(f"Variable {name}: Name doppelt")
        seen.add(name)
        where = f"Variable {name}"
        item = {"name": name, "params": _params(type_id, v.get("params", {}), where, dropped),
                "scale": _num(v.get("scale", 1), f"{where}: Faktor"), "offset": _num(v.get("offset", 0), f"{where}: Offset")}
        label = _text(v.get("label"), f"{where}: Bezeichnung", LABEL_MAX).replace("\n", " ")
        if label and label != name:
            item["label"] = label
        try:
            unit = units.clean(v.get("unit", ""))
        except ValueError as e:
            raise TemplateError(f"{where}: {e}")
        if unit:
            item["unit"] = unit
        m = _meter(v.get("meter"), where)
        if m:
            item["meter"] = m
        w = _write(v.get("write"), where)
        if w:
            item["write"] = w
        if v.get("interval_s") not in (None, "", 0):
            iv = _num(v.get("interval_s"), f"{where}: Abfrageintervall", 0, store.MAX_INTERVAL_S)
            if iv:
                item["interval_s"] = store.var_interval(iv)
        out.append(item)
    tpl["variables"] = out
    notes = [f"Nicht übernommen (unbekannt oder Zugangsdaten): {', '.join(sorted(dropped))}"] if dropped else []
    return tpl, notes


def parse(raw: bytes) -> tuple[dict, list[str]]:
    """Importdatei lesen (Größenlimit, nur JSON) und prüfen."""
    if len(raw) > MAX_BYTES:
        raise TemplateError(f"Datei zu groß (max. {MAX_BYTES // 1024} KB)")
    try:
        obj = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise TemplateError("Datei ist kein gültiges JSON (UTF-8)")
    return validate(obj)


# ---------- Speicher ----------
def _all() -> list[dict]:
    return list((store.get_setting(KEY, {}) or {}).get("items", []))


def _save_all(items: list[dict]):
    store.set_setting(KEY, {"items": items})


def summary(t: dict) -> dict:
    """Kurzfassung für Listen, ohne die Variablen."""
    return {"id": t["id"], "name": t["name"], "type": t["type"], "family": family(t["type"]),
            "description": t.get("description", ""), "count": len(t["variables"]), "created": t.get("created")}


def list_templates() -> list[dict]:
    return sorted((summary(t) for t in _all()), key=lambda t: t["name"].lower())


def get(tid: str) -> dict | None:
    return next((t for t in _all() if t["id"] == tid), None)


def by_name(name: str) -> dict | None:
    return next((t for t in _all() if t["name"] == name), None)


def _unique(name: str, names: set) -> str:
    """Freier Name: hängt bei Bedarf „ (2)“, „ (3)“ … an."""
    if name not in names:
        return name
    for i in range(2, 1000):
        cand = f"{name[:NAME_MAX - 6]} ({i})"
        if cand not in names:
            return cand
    raise TemplateError("Name schon vergeben")


def add(tpl: dict) -> dict:
    """Geprüfte Vorlage speichern (bei gleichem Namen mit Zähler „(2)“)."""
    with _lock:
        items = _all()
        if len(items) >= MAX_TEMPLATES:
            raise TemplateError(f"Höchstens {MAX_TEMPLATES} eigene Vorlagen")
        t = {**tpl, "id": secrets.token_hex(8), "created": int(time.time()),
             "name": _unique(tpl["name"], {x["name"] for x in items})}
        items.append(t)
        if sum(len(json.dumps(x)) for x in items) > MAX_TOTAL:   # liegen als ein Eintrag in der Konfiguration
            raise TemplateError(f"Eigene Vorlagen zusammen zu groß (max. {MAX_TOTAL // 1048576} MB) – nicht benötigte löschen")
        _save_all(items)
    return summary(t)


def update_meta(tid: str, name: str, description: str) -> dict:
    """Name und Beschreibung ändern, die Variablen bleiben. KeyError, wenn es die Vorlage nicht gibt."""
    with _lock:
        items = _all()
        t = next((x for x in items if x["id"] == tid), None)
        if not t:
            raise KeyError(tid)
        name = _text(name, "Name", NAME_MAX, True).replace("\n", " ")
        if any(x["name"] == name and x["id"] != tid for x in items):
            raise TemplateError("Name schon vergeben")
        t["name"], t["description"] = name, _text(description, "Beschreibung", DESC_MAX)
        _save_all(items)
    return summary(t)


def delete(tid: str) -> bool:
    """Vorlage löschen. Damit angelegte Variablen bleiben. False = nicht gefunden."""
    with _lock:
        items = _all()
        rest = [t for t in items if t["id"] != tid]
        _save_all(rest)
    return len(rest) != len(items)


def export(t: dict) -> dict:
    """Vorlage als Datei (ohne interne Felder)."""
    return {k: t[k] for k in ("format", "version", "name", "type", "description", "variables")}


# ---------- Erzeugen ----------
def from_connection(conn: dict, variables: list[dict], name: str, description: str = "") -> dict:
    """Vorlage aus den Variablen einer Verbindung bauen (nur Variablen, keine Verbindungsdaten)."""
    ctype = conn["type"]
    if not allowed_type(ctype):
        raise TemplateError("Für SQL-Abfragen als Quelle gibt es keine Vorlagen")
    off = 1 if _is_modbus(ctype) and conn["params"].get("address_base") == "1-basiert" else 0
    order = conn["params"].get("byte_order")
    vs = []
    for v in variables:
        p = dict(v.get("params") or {})
        if _is_modbus(ctype):
            for k in MODBUS_ADDR_KEYS:
                if p.get(k) not in (None, ""):
                    p[k] = int(p[k]) - off
            if p.get("byte_order") in (None, "", "wie Verbindung") and order:
                p["byte_order"] = order       # Vorlage soll ohne die Verbindung vollständig sein
        item = {"name": v["name"], "params": p, "scale": v.get("scale", 1), "offset": v.get("offset", 0),
                "unit": v.get("unit") or (v.get("meter") or {}).get("unit", "")}
        if (v.get("meter") or {}).get("kind"):
            item["meter"] = v["meter"]
        if v.get("write"):
            item["write"] = v["write"]
        if v.get("interval_s"):
            item["interval_s"] = v["interval_s"]
        vs.append(item)
    tpl, _ = validate({"format": FORMAT, "version": VERSION, "type": ctype, "name": name,
                       "description": description, "variables": vs})
    return tpl


def from_builtin(name: str) -> dict:
    """Eingebaute Modbus-Vorlage im Dateiformat (als Ausgangspunkt für eigene)."""
    from .plugins import _modbus_templates as mt
    rows = mt.TEMPLATES.get(name)
    if rows is None:
        raise KeyError(name)
    vs = []
    for row in rows:
        n, label, rtype, addr, dtype, scale, sf, invalid, unit = row[:9]
        extra = row[9] if len(row) > 9 else {}
        p = {"register_type": rtype, "address": addr, "datatype": dtype, **extra}
        if sf is not None:
            p["sf_address"] = sf
        if invalid:
            p["invalid"] = invalid
        if unit:
            p["unit_id"] = unit
        vs.append({"name": n, "label": label, "params": p, "scale": scale, "offset": 0,
                   "unit": units.from_label(label) or ""})
    return {"format": FORMAT, "version": VERSION, "name": name, "type": "modbus_tcp",
            "description": "Eingebaute Vorlage des Datencollectors", "variables": vs}


def compatible(t: dict, conn_type: str) -> bool:
    """Lässt sich die Vorlage auf diesen Verbindungstyp anwenden?"""
    return family(t["type"]) == family(conn_type)


def items_for(t: dict, conn: dict) -> list[dict]:
    """Vorlage als Liste für „Gefundene Variablen“ der Verbindung (Adressierung angepasst)."""
    if not compatible(t, conn["type"]):
        raise TemplateError("Vorlage passt nicht zu diesem Verbindungstyp")
    modbus = _is_modbus(conn["type"])
    off = 1 if modbus and conn["params"].get("address_base") == "1-basiert" else 0
    items = []
    for v in t["variables"]:
        p = dict(v["params"])
        if modbus:
            for k in MODBUS_ADDR_KEYS:
                if k in p:
                    p[k] = p[k] + off
            info = f"{p.get('datatype', '')} @ {p.get('address', '')}" + (" + SF" if "sf_address" in p else "")
        else:
            info = " ".join(f"{k}={x}" for k, x in list(p.items())[:3])
        if v.get("scale", 1) != 1:
            info += f" × {v['scale']:g}"
        it = {"name": v["name"], "label": v.get("label") or v["name"], "info": info[:200], "params": p,
              "scale": v.get("scale", 1), "offset": v.get("offset", 0), "unit": v.get("unit", "")}
        if v.get("meter"):
            it["meter"] = v["meter"]
        if v.get("write"):
            it["write"] = v["write"]
        if v.get("interval_s"):
            it["interval_s"] = v["interval_s"]
        items.append(it)
    return items
