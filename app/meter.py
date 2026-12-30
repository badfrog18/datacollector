"""Zähler (Strom, Wasser, Gas, Wärme): Zählerstand bereinigen und Verbrauch je Zeitraum berechnen.

Bereinigung (pro Variable, Zustand bleibt über Neustarts erhalten):
* 0-Werte verwerfen (Lesefehler vieler Leseköpfe/Zähler), wenn vorher schon ein Stand da war
* kleines Rückwärtslaufen (Rundung) ignorieren
* Überlauf (z. B. 16/32-Bit-Register oder 99999 -> 0) mit "Überlauf bei" fortführen
* unplausible Sprünge (größer als "max. Verbrauch pro Stunde") und große Rücksprünge erst nach
  3 gleichartigen Werten übernehmen -> dann als Zählertausch: der bereinigte Stand läuft nahtlos weiter
Geschrieben wird der bereinigte Stand. Ohne Tausch/Überlauf ist er identisch mit dem Zähler.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from datetime import datetime, timedelta

from . import store

log = logging.getLogger(__name__)

KINDS = ("strom_bezug", "strom_einspeisung", "wasser", "gas", "waerme", "sonstige")
PERIODS = ("stunde", "tag", "woche", "monat", "jahr")
CONFIRM = 3                 # so viele gleichartige Werte, bis ein Sprung/Rücksprung als echt gilt
JITTER = 1e-4               # relatives Rückwärtslaufen, das als Rundung gilt
SAVE_EVERY_S = 60

_lock = threading.Lock()
_states: dict[int, dict] = {}
_saved: dict[int, float] = {}


def active(cfg) -> bool:
    """Ist die Variable als Zähler eingerichtet?"""
    return bool(cfg) and cfg.get("kind") in KINDS


def _num(x, default=0.0):
    """Zahl oder Vorgabe, wenn die Eingabe leer, Text, NaN oder unendlich ist."""
    try:
        v = float(x)
        return v if v == v and abs(v) != float("inf") else default
    except (TypeError, ValueError):
        return default


def _key(vid):
    return f"meter_state:{int(vid)}"


def state(vid) -> dict:
    """Zustand der Zählerbereinigung (letzter Stand, Korrektur), beim ersten Zugriff aus der Datenbank."""
    with _lock:
        if vid not in _states:
            _states[vid] = store.get_setting(_key(vid), None) or {}
        return _states[vid]


def _save(vid, st, force=False):
    """Zustand speichern, ohne force höchstens alle SAVE_EVERY_S Sekunden, um den Datenträger zu schonen."""
    now = time.time()
    if force or now - _saved.get(vid, 0) >= SAVE_EVERY_S:
        _saved[vid] = now
        try:
            store.set_setting(_key(vid), st)
        except Exception as e:   # Speichern ist nur für Neustarts wichtig
            log.debug("Zählerstand %s nicht gespeichert: %s", vid, e)


def clear_cache():
    """Alle Zustände vergessen, ohne zu speichern (nach Wiederherstellen einer Sicherung)."""
    with _lock:
        _states.clear()
        _saved.clear()


def reset(vid):
    """Zustand vergessen (z. B. nach Änderung der Variable oder auf Wunsch)."""
    with _lock:
        _states.pop(vid, None)
    try:
        store.set_setting(_key(vid), {})
    except Exception:
        pass


def process(vid: int, cfg: dict, raw, now: float | None = None):
    """-> (bereinigter_stand | None, ereignis | None). None = diesen Wert nicht schreiben."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return raw, None
    try:
        raw = float(raw)
    except OverflowError:
        raw = math.inf
    if not math.isfinite(raw):   # ein einziges „unendlich“ bliebe sonst für immer der höchste Stand
        return None, "ungültiger Wert verworfen"
    now = time.time() if now is None else now
    st = state(vid)
    if "raw" not in st:
        st.update(raw=raw, off=0.0, clean=raw, ts=now)
        _save(vid, st, True)
        return raw, None
    last, off = st["raw"], st.get("off", 0.0)
    rollover = _num(cfg.get("rollover"))
    max_h = _num(cfg.get("max_per_h"))
    if cfg.get("ignore_zero", True) and raw == 0 and last != 0:
        return None, "0-Wert verworfen"
    d = raw - last
    event = None
    suspicious = False
    if d < 0:
        if rollover > 0 and last >= rollover * 0.5 and raw < rollover * 0.5:
            d = raw + rollover - last
            if max_h > 0 and d > max_h * max((now - st["ts"]) / 3600, 1 / 60):
                suspicious = True
            else:
                off += rollover
                event = "Überlauf"
        elif -d <= max(abs(last) * JITTER, 1e-3):
            return None, None              # Rundung: Stand bleibt
        else:
            suspicious = True
    elif max_h > 0 and d > max_h * max((now - st["ts"]) / 3600, 1 / 60):
        suspicious = True
    if suspicious:
        p = st.get("pend")
        ok_next = p and raw >= p["last"] and (max_h <= 0 or raw - p["last"] <= max_h * max((now - p["ts"]) / 3600, 1 / 60))
        if ok_next:
            p.update(n=p["n"] + 1, last=raw, ts=now)
        else:
            p = st["pend"] = {"first": raw, "last": raw, "n": 1, "ts": now}
        if p["n"] < CONFIRM:
            return None, "unplausibler Wert verworfen"
        # bestätigt: neuer Zähler bzw. neuer Stand -> nahtlos weiterführen
        off = st["clean"] - p["first"]
        st.pop("pend", None)
        event = "Zählertausch erkannt"
        clean = round(max(raw + off, st["clean"]), 6)
        st.update(raw=raw, off=off, clean=clean, ts=now)
        _save(vid, st, True)
        return clean, event
    st.pop("pend", None)
    clean = round(max(raw + off, st["clean"]), 6)
    st.update(raw=raw, off=off, clean=clean, ts=now)
    _save(vid, st, event is not None)
    return clean, event


def flush():
    """Alle Zustände sofort speichern (Programmende)."""
    with _lock:
        items = list(_states.items())
    for vid, st in items:
        if st:
            _save(vid, st, True)


# ---------------------------------------------------------------- Verbrauch je Zeitraum

def _stichtag(cfg) -> tuple[int, int]:
    """Beginn des Abrechnungsjahrs als (Monat, Tag), Vorgabe 1. Januar."""
    try:
        m, d = (int(x) for x in str(cfg.get("stichtag") or "01-01").split("-"))
        datetime(2001, m, d)
        return m, d
    except Exception:
        return 1, 1


def _floor(dt: datetime, period: str, sd=(1, 1)) -> datetime:
    """Beginn des Zeitraums, in dem dt liegt. sd = Stichtag, zählt nur beim Jahr."""
    if period == "stunde":
        return dt.replace(minute=0, second=0, microsecond=0)
    day = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "tag":
        return day
    if period == "woche":
        return day - timedelta(days=day.weekday())
    if period == "monat":
        return day.replace(day=1)
    m, d = sd
    y = day.year if (day.month, day.day) >= (m, d) else day.year - 1
    return datetime(y, m, min(d, 28) if m == 2 and d == 29 else d)


def _next(dt: datetime, period: str) -> datetime:
    """Beginn des folgenden Zeitraums. dt muss selbst ein Beginn sein."""
    if period == "stunde":
        return datetime.fromtimestamp(dt.timestamp() + 3600)   # korrekt auch bei Zeitumstellung
    if period == "tag":
        return datetime(dt.year, dt.month, dt.day) + timedelta(days=1)
    if period == "woche":
        return datetime(dt.year, dt.month, dt.day) + timedelta(days=7)
    if period == "monat":
        return datetime(dt.year + dt.month // 12, dt.month % 12 + 1, 1)
    return dt.replace(year=dt.year + 1)


def bounds(start: float, end: float, period: str, cfg: dict | None = None, limit: int = 2000) -> list[float]:
    """Grenzen der Zeiträume (Ortszeit) als Unix-Sekunden, erste <= start, letzte >= end."""
    if not (math.isfinite(start) and math.isfinite(end)) or start > end:
        raise ValueError("Zeitbereich ungültig")
    sd = _stichtag(cfg or {})
    try:
        b = _floor(datetime.fromtimestamp(start), period, sd)
        out = [b.timestamp()]
        while out[-1] < end and len(out) <= limit:
            b = _next(b, period)
            out.append(b.timestamp())
    except (OverflowError, OSError, ValueError):
        raise ValueError("Zeitbereich außerhalb des gültigen Datumsbereichs") from None
    return out


def bucket_for(period: str, start: float, end: float) -> int:
    """Rastergröße der Abfrage: fein genug für Stunden-/Tagesgrenzen, aber nicht zu viele Punkte."""
    if period == "stunde" or end - start <= 400 * 86400:
        return 3600
    return 86400


def consumption(points: list[list], bnds: list[float], now: float | None = None) -> list[list]:
    """points: [[ts_ms, höchster Stand im Raster], ...] (sortiert, Raster beginnt bei ts).
    -> [[von_s, bis_s, verbrauch | None, stand_von | None, stand_bis | None], ...]"""
    now = time.time() if now is None else now
    pts = [(p[0] / 1000, p[1]) for p in points if p and p[1] is not None]
    out = []
    j = 0
    last_before = None

    def reading_before(t):
        """Letzter Zählerstand vor t. Die Grenzen kommen aufsteigend, daher genügt ein Durchlauf."""
        nonlocal j, last_before
        while j < len(pts) and pts[j][0] < t:
            last_before = pts[j][1]
            j += 1
        return last_before
    for a, b in zip(bnds, bnds[1:]):
        r0 = reading_before(a)
        if r0 is None:   # erster Wert erst innerhalb des Zeitraums
            r0 = next((v for t, v in pts if a <= t < b), None)
        r1 = reading_before(b) if b <= now else (pts[-1][1] if pts and pts[-1][0] >= a else None)
        val = None if r0 is None or r1 is None else round(max(0.0, r1 - r0), 6)
        out.append([a, b, val, r0, r1])
    return out


# ---------------------------------------------------------------- Vorbelegung beim Variablen-Suchen
import re as _re

_IN = _re.compile(r"(total_?in|e_?in\b|energy_?in|bezug|import|1[._]8[._]0|(^|[^0-9])180($|[^0-9]))", _re.I)
_OUT = _re.compile(r"(total_?out|e_?out\b|energy_?out|einspeis|export|2[._]8[._]0|(^|[^0-9])280($|[^0-9]))", _re.I)


def preset(kind: str, unit: str = "") -> dict:
    """Vorbelegte Zähler-Einstellungen für gefundene Variablen."""
    return {"kind": kind, "unit": unit, "rollover": 0, "max_per_h": 0, "ignore_zero": True, "stichtag": "01-01"}


def obis_preset(code: str, unit: str = "") -> dict | None:
    """OBIS 1.8.x = Bezug, 2.8.x = Einspeisung (Zählerstände von Stromzählern)."""
    c = code.split(":", 1)[-1].split("*")[0]
    u = unit if unit in ("kWh", "Wh", "MWh") else "kWh"
    if _re.fullmatch(r"1\.8\.\d", c):
        return preset("strom_bezug", u)
    if _re.fullmatch(r"2\.8\.\d", c):
        return preset("strom_einspeisung", u)
    return None


def name_preset(path: str) -> dict | None:
    """Tasmota-SML-Namen wie Total_in, E_out, Bezug_kWh."""
    if _re.search(r"power|leistung|_cur|volt|amp|freq", path, _re.I):
        return None
    if _OUT.search(path):
        return preset("strom_einspeisung", "kWh")
    if _IN.search(path):
        return preset("strom_bezug", "kWh")
    return None
