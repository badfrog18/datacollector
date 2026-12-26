"""Dashboards: frei anordenbare Kacheln in der Weboberfläche.

Kacheltypen: Wert, Anzeige (Gauge), Verlaufslinie, Statuslampe, Füllstand, Verbrauchsbalken, Heatmap
(je eine Variable), mehrere Kurven, Zustands-Zeitleiste, Energiefluss, Anlagenbild (mehrere Variablen in
"items") und offene Alarme (ohne Variable).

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
KINDS = ("value", "gauge", "spark", "lamp", "level", "bars", "heatmap", "multi", "timeline", "flow", "image", "alarms")
SINGLE = ("value", "gauge", "spark", "lamp", "level", "bars", "heatmap")   # eine Variable in c/f
MULTI = ("multi", "timeline", "flow", "image")                              # Variablen in items
DB_KINDS = ("spark", "multi", "bars", "heatmap", "timeline")                # lesen aus der Datenbank
RANGES = (900, 3600, 6 * 3600, 12 * 3600, 86400, 2 * 86400, 3 * 86400, 7 * 86400, 30 * 86400)
SPARK_POINTS = 120
MULTI_POINTS = 240
TIMELINE_POINTS = 480
BAR_PERIODS = ("stunde", "tag", "woche", "monat", "jahr")
BAR_COUNT_DEFAULT = {"stunde": 24, "tag": 14, "woche": 12, "monat": 12, "jahr": 5}
MAX_BARS = 60
HEAT_WEEKS = (1, 2, 4, 8, 12)
FLOW_ROLES = ("pv", "grid", "bat", "home", "ev", "soc")
LAMP_MODES = ("ok", "fault", "warn")
MAX_ITEMS = {"multi": 6, "timeline": 8, "flow": len(FLOW_ROLES), "image": 30}
_ID = re.compile(r"[0-9a-f]{8}")
IMG_ID = re.compile(r"[0-9a-f]{16}")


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
    """Text ohne Rand, auf n Zeichen gekürzt."""
    return str(x or "").strip()[:n]


def _int(x, default, lo, hi):
    """Ganze Zahl im Bereich lo bis hi, bei unlesbarer Eingabe die Vorgabe."""
    try:
        v = int(x)
    except (TypeError, ValueError):
        return default
    return min(hi, max(lo, v))


def _bool(x) -> bool:
    """Ja/Nein aus JSON oder Text. Alles Unbekannte gilt als Nein."""
    return x is True or (isinstance(x, str) and x.strip().lower() in ("1", "true", "on", "ja"))


def _items(t: dict, kind: str, known) -> list[dict]:
    """Variablenliste der Mehrfach-Kacheln prüfen (Kurven, Zeitleiste, Energiefluss, Anlagenbild)."""
    raw = t.get("items") or []
    if not isinstance(raw, list):
        raise ValueError("Ungültige Variablenliste")
    if len(raw) > MAX_ITEMS[kind]:
        raise ValueError(f"Höchstens {MAX_ITEMS[kind]} Variablen in dieser Kachel")
    out, roles = [], set()
    for it in raw:
        if not isinstance(it, dict):
            raise ValueError("Ungültige Variablenliste")
        c, f = _text(it.get("c"), 200), _text(it.get("f"), 200)
        if not c or not f:
            raise ValueError("Variable wählen")
        if known is not None and (c, f) not in known:
            raise ValueError(f"Variable {c} / {f} nicht gefunden")
        x = {"c": c, "f": f, "label": _text(it.get("label"), 40)}
        if kind == "flow":
            role = it.get("role")
            if role not in FLOW_ROLES:
                raise ValueError("Energiefluss: unbekannte Rolle")
            if role in roles:
                raise ValueError("Energiefluss: jede Rolle nur einmal")
            roles.add(role)
            x["role"] = role
            x["inv"] = _bool(it.get("inv"))
        if kind == "image":
            try:
                px, py = _num(it.get("x"), 0, 100), _num(it.get("y"), 0, 100)
            except (TypeError, ValueError):
                raise ValueError("Anlagenbild: Position in Prozent (0 bis 100)")
            x["x"] = 50.0 if px is None else round(px, 2)
            x["y"] = 50.0 if py is None else round(py, 2)
            x["dec"] = _int(it.get("dec"), -1, -1, 6)
        out.append(x)
    if not out and kind != "image":
        raise ValueError("Mindestens eine Variable wählen")
    return out


def clean_tile(t: dict, known: set[tuple[str, str]] | None = None) -> dict:
    """Kachel aus Oberfläche, Import oder MCP prüfen und auf bekannte Felder reduzieren. known: vorhandene
    Variablen als (Verbindung, Name); None lässt auch unbekannte zu."""
    if not isinstance(t, dict):
        raise ValueError("Ungültige Kachel")
    kind = t.get("kind") or "value"
    if kind not in KINDS:
        raise ValueError("Unbekannter Kacheltyp")
    c, f = _text(t.get("c"), 200), _text(t.get("f"), 200)
    if kind in SINGLE:
        if not c or not f:
            raise ValueError("Variable wählen")
        if known is not None and (c, f) not in known:
            raise ValueError(f"Variable {c} / {f} nicht gefunden")
    else:
        c = f = ""
    try:
        lo_, hi_ = _num(t.get("min"), -1e15, 1e15), _num(t.get("max"), -1e15, 1e15)
        warn_lo, warn_hi = _num(t.get("lo"), -1e15, 1e15), _num(t.get("hi"), -1e15, 1e15)
    except (TypeError, ValueError):
        raise ValueError("Min/Max und Warngrenzen müssen Zahlen sein")
    if kind in ("gauge", "level"):
        lo_ = 0.0 if lo_ is None else lo_
        hi_ = 100.0 if hi_ is None else hi_
    if lo_ is not None and hi_ is not None and lo_ >= hi_:
        raise ValueError("Min muss kleiner als Max sein")
    tid = str(t.get("id") or "")
    rng = _int(t.get("range_s"), 3600, 60, 30 * 86400)
    out = {
        "id": tid if _ID.fullmatch(tid) else secrets.token_hex(4),
        "kind": kind, "c": c, "f": f,
        "title": _text(t.get("title"), 80),
        "w": _int(t.get("w"), 1, 1, 4), "h": _int(t.get("h"), 1, 1, 3),
        "min": lo_, "max": hi_, "lo": warn_lo, "hi": warn_hi,
        "dec": _int(t.get("dec"), -1, -1, 6),
        "range_s": rng if rng in RANGES else 3600,
    }
    # Zusatzfelder nur bei den neuen Kacheltypen, damit bestehende Kacheln (Export, MCP) gleich bleiben
    if kind in MULTI:
        out["items"] = _items(t, kind, known)
    if kind == "lamp":
        mode = t.get("mode")
        out.update(mode=mode if mode in LAMP_MODES else "ok", inv=_bool(t.get("inv")),
                   on_lbl=_text(t.get("on_lbl"), 30), off_lbl=_text(t.get("off_lbl"), 30))
    if kind in ("timeline", "lamp"):
        try:
            thr = _num(t.get("thr"), -1e15, 1e15)
        except (TypeError, ValueError):
            raise ValueError("Schaltschwelle muss eine Zahl sein")
        out["thr"] = 0.5 if thr is None else thr
    if kind == "bars":
        per = t.get("period") if t.get("period") in BAR_PERIODS else "tag"
        out.update(period=per, count=_int(t.get("count"), BAR_COUNT_DEFAULT[per], 1, MAX_BARS),
                   compare=_bool(t.get("compare")))
    if kind == "heatmap":
        wk = _int(t.get("weeks"), 4, 1, 12)
        out["weeks"] = wk if wk in HEAT_WEEKS else 4
    if kind == "image":
        img = str(t.get("img") or "")
        if not IMG_ID.fullmatch(img):
            raise ValueError("Anlagenbild: Bild hochladen")
        out["img"] = img
    if kind == "alarms":
        out["scope"] = "all" if t.get("scope") == "all" else "dash"
    return out


def tile_vars(t: dict) -> list[tuple[str, str]]:
    """Alle Variablen (Verbindung, Name), die eine Kachel verwendet."""
    if t.get("kind") in MULTI:
        return [(x["c"], x["f"]) for x in t.get("items", [])]
    return [(t["c"], t["f"])] if t.get("c") else []


def images_used(items: list[dict] | None = None) -> set[str]:
    """IDs aller Bilder, die in Dashboards vorkommen; der Rest darf aufgeräumt werden."""
    return {t["img"] for d in (load() if items is None else items) for t in d.get("tiles", []) if t.get("img")}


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
    """Dashboard anlegen oder ersetzen. Namen sind eindeutig, Groß-/Kleinschreibung zählt nicht."""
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
    """Dashboard löschen, False wenn es keines mit dieser ID gibt."""
    items = load()
    rest = [x for x in items if x["id"] != did]
    if len(rest) == len(items):
        return False
    save_all(rest)
    return True


_index: tuple | None = None   # (Stand der Konfiguration, Ergebnis von var_index)


def var_index() -> dict[tuple[str, str], tuple[dict, dict]]:
    """(Verbindungsname, Variablenname) -> (Verbindung, Variable). Nur lesen, das Ergebnis ist gemeinsam.

    Bleibt bis zur nächsten Änderung der Konfiguration gespeichert: Jedes offene Dashboard braucht den Index alle
    5 s, und bei 5000 Variablen war das Aufbauen der größte Teil der Rechenzeit."""
    global _index
    gen = store.config_gen()
    hit = _index
    if hit is not None and hit[0] == gen:
        return hit[1]
    out = {}
    for c in store.list_connections():
        for v in store.list_variables(c["id"]):
            out[(c["name"], v["name"])] = (c, v)
    _index = (gen, out)
    return out


def _live_one(idx, status, unit_of, now, c_name, f_name) -> dict:
    """Aktueller Wert einer Variable mit Zustand: missing, stopped, disabled, error, wait, stale oder ok."""
    cv = idx.get((c_name, f_name))
    if not cv:
        return {"state": "missing"}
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
    return r


def live(d: dict, status: dict, unit_of, now: float) -> dict:
    """Aktueller Wert je Kachel aus dem Zustand der Verbindungen (collector.Manager.status()).
    Mehrfach-Kacheln bekommen {"items": [wert je Variable]}."""
    idx = var_index()
    out = {}
    for t in d.get("tiles", []):
        if t.get("kind") == "alarms":
            continue
        if t.get("kind") in MULTI:
            out[t["id"]] = {"state": "ok", "items": [_live_one(idx, status, unit_of, now, x["c"], x["f"])
                                                     for x in t.get("items", [])]}
        else:
            out[t["id"]] = _live_one(idx, status, unit_of, now, t["c"], t["f"])
    return out


def _meas(c: dict, v: dict) -> str:
    """Measurement, unter dem die Variable gespeichert wird: eigenes, sonst das der Verbindung, sonst deren
    Name."""
    return v.get("measurement") or c.get("measurement") or c["name"]


def spark_groups(d: dict) -> dict[tuple[int, str, str, int], list[tuple[str, str]]]:
    """Verlaufslinien und Kurven gebündelt je (Zeitraum, Verbindung, Measurement, Punkte): [(schlüssel, feld)].
    Schlüssel = Kachel-ID (Verlaufslinie) bzw. "Kachel-ID:Index" (mehrere Kurven)."""
    idx = var_index()
    groups = {}
    for t in d.get("tiles", []):
        if t["kind"] == "spark":
            refs, pts = [(t["id"], t["c"], t["f"])], SPARK_POINTS
        elif t["kind"] == "multi":
            refs, pts = [(f"{t['id']}:{i}", x["c"], x["f"]) for i, x in enumerate(t.get("items", []))], MULTI_POINTS
        else:
            continue
        for key, cn, fn in refs:
            cv = idx.get((cn, fn))
            if not cv:
                continue
            c, v = cv
            groups.setdefault((t["range_s"], c["name"], _meas(c, v), pts), []).append((key, v["name"]))
    return groups


def var_ref(cn: str, fn: str, idx=None):
    """(Verbindungsname, Measurement, Variable) oder None."""
    cv = (idx or var_index()).get((cn, fn))
    if not cv:
        return None
    c, v = cv
    return c["name"], _meas(c, v), v
