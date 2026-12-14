"""Dashboards: frei anordenbare Kacheln (Wert, Anzeige/Gauge, Verlaufslinie) in der Weboberfläche.

Gespeichert in settings "dashboards" = {"items": [dashboard, ...]}. Kacheln verweisen über
Verbindungs- und Variablennamen (c, f) auf Variablen, damit Export/Import und Umbenennen der IDs
nichts kaputt machen. Die Reihenfolge der Kacheln ist die Anordnung im Raster.
"""
import math
import re
import secrets

from . import store

KEY = "dashboards"
MAX_DASHBOARDS = 50
MAX_TILES = 60
KINDS = ("value", "gauge", "spark")
RANGES = (900, 3600, 6 * 3600, 86400, 7 * 86400)
SPARK_POINTS = 120
_ID = re.compile(r"[0-9a-f]{8}")


def _num(x, lo=None, hi=None):
    """Zahl oder None (leer); unendlich/NaN und Werte außerhalb der Grenzen gelten als Fehler."""
    if x is None or (isinstance(x, str) and not x.strip()):
        return None
    if isinstance(x, bool):
        raise ValueError
    v = float(str(x).replace(",", ".")) if isinstance(x, str) else float(x)
    if not math.isfinite(v) or (lo is not None and v < lo) or (hi is not None and v > hi):
        raise ValueError
    return v


def _text(x, n):
    return str(x or "").strip()[:n]


def _int(x, default, lo, hi):
    try:
        v = int(x)
    except (TypeError, ValueError):
        return default
    return min(hi, max(lo, v))


def clean_tile(t: dict, known: set[tuple[str, str]] | None = None) -> dict:
    if not isinstance(t, dict):
        raise ValueError("Ungültige Kachel")
    kind = t.get("kind") or "value"
    if kind not in KINDS:
        raise ValueError("Unbekannter Kacheltyp")
    c, f = _text(t.get("c"), 200), _text(t.get("f"), 200)
    if not c or not f:
        raise ValueError("Variable wählen")
    if known is not None and (c, f) not in known:
        raise ValueError(f"Variable {c} / {f} nicht gefunden")
    try:
        lo_, hi_ = _num(t.get("min"), -1e15, 1e15), _num(t.get("max"), -1e15, 1e15)
        warn_lo, warn_hi = _num(t.get("lo"), -1e15, 1e15), _num(t.get("hi"), -1e15, 1e15)
    except (TypeError, ValueError):
        raise ValueError("Min/Max und Warngrenzen müssen Zahlen sein")
    if kind == "gauge":
        lo_ = 0.0 if lo_ is None else lo_
        hi_ = 100.0 if hi_ is None else hi_
    if lo_ is not None and hi_ is not None and lo_ >= hi_:
        raise ValueError("Min muss kleiner als Max sein")
    tid = str(t.get("id") or "")
    rng = _int(t.get("range_s"), 3600, 60, 7 * 86400)
    return {
        "id": tid if _ID.fullmatch(tid) else secrets.token_hex(4),
        "kind": kind, "c": c, "f": f,
        "title": _text(t.get("title"), 80),
        "w": _int(t.get("w"), 1, 1, 4), "h": _int(t.get("h"), 1, 1, 3),
        "min": lo_, "max": hi_, "lo": warn_lo, "hi": warn_hi,
        "dec": _int(t.get("dec"), -1, -1, 6),
        "range_s": rng if rng in RANGES else 3600,
    }


def clean(d: dict, target_ids: set[int], known: set[tuple[str, str]] | None = None) -> dict:
    """Dashboard prüfen und normieren. ValueError mit deutscher Meldung bei Fehlern."""
    if not isinstance(d, dict):
        raise ValueError("Ungültiges Dashboard")
    name = _text(d.get("name"), 100)
    if not name:
        raise ValueError("Name eingeben (höchstens 100 Zeichen)")
    target = d.get("target")
    if target in ("", None):
        target = None
    else:
        try:
            target = int(target)
        except (TypeError, ValueError):
            raise ValueError("Datenbank nicht gefunden oder ohne Verlauf")
        if target not in target_ids:
            raise ValueError("Datenbank nicht gefunden oder ohne Verlauf")
    tiles = d.get("tiles") or []
    if not isinstance(tiles, list):
        raise ValueError("Ungültige Kacheln")
    if len(tiles) > MAX_TILES:
        raise ValueError(f"Höchstens {MAX_TILES} Kacheln je Dashboard")
    out, seen = [], set()
    for t in tiles:
        ct = clean_tile(t, known)
        while ct["id"] in seen:
            ct["id"] = secrets.token_hex(4)
        seen.add(ct["id"])
        out.append(ct)
    did = str(d.get("id") or "")
    return {"id": did if _ID.fullmatch(did) else secrets.token_hex(4), "name": name,
            "shared": bool(d.get("shared", True)), "target": target, "tiles": out}


def load() -> list[dict]:
    return list((store.get_setting(KEY, {}) or {}).get("items", []))


def save_all(items: list[dict]):
    store.set_setting(KEY, {"items": items})


def visible(items: list[dict], role: str) -> list[dict]:
    """Admin und Bearbeiter sehen alle, Betrachter nur freigegebene."""
    return items if role in ("admin", "bearbeiter") else [d for d in items if d.get("shared")]


def upsert(d: dict) -> dict:
    items = load()
    for x in items:
        if x["id"] != d["id"] and x["name"].lower() == d["name"].lower():
            raise ValueError("Ein Dashboard mit diesem Namen gibt es schon")
    idx = next((i for i, x in enumerate(items) if x["id"] == d["id"]), None)
    if idx is None:
        if len(items) >= MAX_DASHBOARDS:
            raise ValueError(f"Höchstens {MAX_DASHBOARDS} Dashboards")
        items.append(d)
    else:
        items[idx] = d
    save_all(items)
    return d


def delete(did: str) -> bool:
    items = load()
    rest = [x for x in items if x["id"] != did]
    if len(rest) == len(items):
        return False
    save_all(rest)
    return True


def var_index() -> dict[tuple[str, str], tuple[dict, dict]]:
    """(Verbindungsname, Variablenname) -> (Verbindung, Variable)."""
    out = {}
    for c in store.list_connections():
        for v in store.list_variables(c["id"]):
            out[(c["name"], v["name"])] = (c, v)
    return out


def live(d: dict, status: dict, unit_of, now: float) -> dict:
    """Aktueller Wert je Kachel aus dem Zustand der Verbindungen (collector.Manager.status())."""
    idx = var_index()
    out = {}
    for t in d.get("tiles", []):
        cv = idx.get((t["c"], t["f"]))
        if not cv:
            out[t["id"]] = {"state": "missing"}
            continue
        c, v = cv
        st = status.get(c["id"]) or {}
        e = (st.get("values") or {}).get(str(v["id"])) or {}
        val = e.get("value")
        if isinstance(val, float) and not math.isfinite(val):
            val = None
        r = {"value": val, "ts": e.get("ts"), "unit": unit_of(v)}
        if not st.get("running"):
            r["state"] = "stopped"
        elif not v.get("enabled", True):
            r["state"] = "disabled"
        elif e.get("error") or st.get("error"):
            r["state"] = "error"
        elif e.get("ts") is None:
            r["state"] = "wait"
        else:
            iv = max(1.0, float(c.get("interval_s") or 1))
            r["state"] = "stale" if now - e["ts"] > max(60.0, 3 * iv + 10) else "ok"
        out[t["id"]] = r
    return out


def spark_groups(d: dict) -> dict[tuple[int, str, str], list[tuple[str, str]]]:
    """Verlaufslinien gebündelt je (Zeitraum, Verbindung, Measurement): [(kachel_id, feld)]."""
    idx = var_index()
    groups = {}
    for t in d.get("tiles", []):
        if t["kind"] != "spark":
            continue
        cv = idx.get((t["c"], t["f"]))
        if not cv:
            continue
        c, v = cv
        meas = v.get("measurement") or c.get("measurement") or c["name"]
        groups.setdefault((t["range_s"], c["name"], meas), []).append((t["id"], v["name"]))
    return groups
