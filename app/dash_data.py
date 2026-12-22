"""Daten der Dashboard-Kacheln, die aus der Datenbank lesen: Verbrauchsbalken, Heatmap, Zustands-Zeitleiste.

Nur reine Rechenfunktionen und ein kleiner Zwischenspeicher; die Abfragen selbst laufen in app/web/dashboards.py über
dbquery.history/consumption und damit über die Grenzen für gleichzeitige Datenbank-Abfragen (app/web/dbquery.py run).
Der Zwischenspeicher gilt für alle Benutzer: zehn offene Handys mit demselben Dashboard fragen die
Datenbank nicht zehnmal ab, und Balken/Heatmap ändern sich ohnehin nur langsam.
"""
import json
import threading
import time
from datetime import datetime

from . import meter

# ---------------------------------------------------------------- Zwischenspeicher
_CACHE: dict = {}
_LOCK = threading.Lock()
MAX_CACHE = 256
_PERIOD_S = {"stunde": 3600, "tag": 86400, "woche": 7 * 86400, "monat": 31 * 86400, "jahr": 366 * 86400}


def ttl(t: dict) -> float:
    """Wie lange das Ergebnis einer Kachel gilt (Sekunden)."""
    k = t["kind"]
    if k == "bars":
        return {"stunde": 120, "tag": 300, "woche": 600}.get(t.get("period"), 900)
    if k == "heatmap":
        return 1800
    return min(900.0, max(55.0, t.get("range_s", 3600) / 480))


def cache_key(target: int, t: dict, extra=None) -> str:
    """Schlüssel aus allen Einstellungen, die das Ergebnis bestimmen. Titel, Größe und Skala gehören nicht
    dazu, so teilen sich gleiche Kacheln ein Ergebnis."""
    keep = {k: v for k, v in t.items() if k not in ("id", "title", "w", "h", "dec", "lo", "hi", "min", "max")}
    return json.dumps([target, keep, extra], sort_keys=True, default=str)


def cache_get(key: str, now: float | None = None):
    """Zwischengespeichertes Ergebnis oder None, wenn es fehlt oder abgelaufen ist."""
    now = time.time() if now is None else now
    with _LOCK:
        e = _CACHE.get(key)
        if e and e[0] > now:
            return e[1]
    return None


def cache_put(key: str, value, life: float, now: float | None = None):
    """Ergebnis für life Sekunden merken. Ist der Speicher voll, fallen abgelaufene Einträge weg, sonst die
    ältesten 32."""
    now = time.time() if now is None else now
    with _LOCK:
        if len(_CACHE) >= MAX_CACHE:
            for k in [k for k, e in _CACHE.items() if e[0] <= now] or sorted(_CACHE, key=lambda k: _CACHE[k][0])[:32]:
                _CACHE.pop(k, None)
        _CACHE[key] = (now + life, value)


def cache_clear():
    """Alles verwerfen (nur in Tests gebraucht)."""
    with _LOCK:
        _CACHE.clear()


# ---------------------------------------------------------------- Verbrauchsbalken
def bar_range(period: str, count: int, compare: bool, cfg: dict | None, now: float) -> tuple[float, float]:
    """Beginn/Ende der Abfrage: die letzten count Zeiträume (mit Vergleich doppelt so viele), letzter = laufender."""
    n = count * (2 if compare else 1)
    b = meter.bounds(now - (n + 1) * _PERIOD_S[period], now, period, cfg)
    b = b[-(n + 1):]
    return b[0], b[-1]


def split_bars(bars: list[list], count: int, compare: bool) -> dict:
    """[[von, bis, wert], ...] (zeitlich sortiert) -> {"bars": letzte count, "prev": count davor oder None}."""
    bars = [[a, b, v] for a, b, v, *_ in bars]
    cur = bars[-count:]
    prev = bars[-2 * count:-count] if compare else None
    if prev is not None and len(prev) < count:
        prev = [[None, None, None]] * (count - len(prev)) + prev
    return {"bars": cur, "prev": prev}


def mean_bars(points: list[list], bnds: list[float]) -> list[list]:
    """Mittelwert je Zeitraum aus feinen Rasterwerten [[ts_ms, mittel], ...] (Variablen ohne Zähler)."""
    out, j = [], 0
    pts = [(p[0] / 1000, p[1]) for p in points if p and p[1] is not None]
    for a, b in zip(bnds, bnds[1:]):
        while j < len(pts) and pts[j][0] < a:
            j += 1
        vals = []
        k = j
        while k < len(pts) and pts[k][0] < b:
            vals.append(pts[k][1])
            k += 1
        out.append([a, b, round(sum(vals) / len(vals), 6) if vals else None])
    return out


# ---------------------------------------------------------------- Heatmap
def heatmap(values: list[tuple[float, float]]) -> list[list]:
    """[(beginn_s, wert)] je Stunde -> 7×24 Mittelwerte (Mo..So × 0..23 Uhr, Ortszeit), None ohne Werte."""
    acc = [[[0.0, 0] for _ in range(24)] for _ in range(7)]
    for ts, v in values:
        if v is None:
            continue
        dt = datetime.fromtimestamp(ts)
        cell = acc[dt.weekday()][dt.hour]
        cell[0] += v
        cell[1] += 1
    return [[round(s / n, 6) if n else None for s, n in row] for row in acc]


# ---------------------------------------------------------------- Zustands-Zeitleiste
def _state(p, thr):
    """Rasterwert [ts, mittel, min, max, n] -> (Zustand 0/1 oder "m" = gemischt, Anteil ein)."""
    _, mean, lo, hi = p[0], p[1], p[2], p[3]
    if lo is None or hi is None:
        return (None, 0.0)
    if lo > thr:
        return (1, 1.0)
    if hi <= thr:
        return (0, 0.0)
    frac = (mean - lo) / (hi - lo) if mean is not None and hi > lo else 0.5
    return ("m", min(1.0, max(0.0, frac)))


def _thin(seg: list[list], s_ms: float, e_ms: float, n: int = 480) -> list[list]:
    """Abschnitte für die Anzeige auf n Raster zusammenfassen (Laufzeit und Starts sind da schon gezählt)."""
    w = (e_ms - s_ms) / n
    on, known = [0.0] * n, [0.0] * n
    for a, b, st, fr in seg:
        if st is None:
            continue
        k = max(0, min(n - 1, int((a - s_ms) / w)))
        while k < n and s_ms + k * w < b:
            part = min(b, s_ms + (k + 1) * w) - max(a, s_ms + k * w)
            if part > 0:
                known[k] += part
                on[k] += part * (1.0 if st == 1 else fr if st == 2 else 0.0)
            k += 1
    out: list[list] = []
    for k in range(n):
        fr = on[k] / known[k] if known[k] else 0.0
        code = None if known[k] < w / 2 else 1 if fr > 0.99 else 0 if fr < 0.01 else 2
        a, b = s_ms + k * w, s_ms + (k + 1) * w
        if out and code != 2 and out[-1][2] == code:
            out[-1][1] = b
        else:
            out.append([a, b, code, round(fr, 3)])
    return out


def timeline(points: list[list], start: float, end: float, bucket: int, thr: float = 0.5,
             max_gap: float | None = None) -> dict:
    """Ein/Aus-Abschnitte aus Rasterwerten agg="stats" ([[ts_ms, mittel, min, max, n], ...], darf vor start beginnen).

    Lücken (Aufzeichnung nur bei Änderung) füllt der Zustand, der danach wieder gemeldet wird; ist das ein
    gemischtes Raster, gilt der Zustand davor. Ein Raster mit Wechsel darin heißt "gemischt": Laufzeit dann
    anteilig, Starts sind dann die Mindestzahl ("approx").
    Lücken länger als max_gap Sekunden bleiben „keine Daten“ (Verbindung oder Collector war weg).
    -> {"seg": [[von_ms, bis_ms, zustand(0/1/2/None), anteil]], "on_s", "starts", "approx"}"""
    b_ms = bucket * 1000
    s_ms, e_ms = start * 1000, end * 1000
    pts = sorted((p for p in points if p and len(p) >= 4), key=lambda p: p[0])
    raw = []   # (von, bis, zustand, anteil)
    for i, p in enumerate(pts):
        st, fr = _state(p, thr)
        a = p[0]
        if raw and a > raw[-1][1]:   # Lücke füllen
            prev = raw[-1][2]
            fill = st if st in (0, 1) else prev
            if fill == "m" or (max_gap is not None and (a - raw[-1][1]) / 1000 > max_gap):
                fill = None
            raw.append((raw[-1][1], a, fill, 1.0 if fill == 1 else 0.0))
        raw.append((a, a + b_ms, st, fr))
    if raw and raw[-1][1] < e_ms and raw[-1][2] in (0, 1) \
            and (max_gap is None or (e_ms - raw[-1][1]) / 1000 <= max_gap):   # bis jetzt fortschreiben
        last = raw[-1]
        raw.append((last[1], e_ms, last[2], last[3]))
    on_s, starts, approx = 0.0, 0, False
    seg = []
    last_def = None    # letzter eindeutiger Zustand
    in_mixed = None    # (Zustand vor einem Block gemischter Raster, Zahl der gemischten Raster)

    def mixed_starts(before, n, after):
        """Mindestzahl der Starts in n gemischten Rastern: je Raster mindestens ein Wechsel, passend zu Anfang und Ende."""
        a_, b_ = before or 0, after or 0
        n += (n + a_ + b_) % 2
        return (n + b_ - a_) // 2
    for a, b, st, fr in raw:
        a2, b2 = max(a, s_ms), min(b, e_ms)
        inside = b2 > a2
        if inside:
            if st == 1:
                on_s += (b2 - a2) / 1000
            elif st == "m":
                on_s += fr * (b2 - a2) / 1000
        if st == "m":
            if inside:
                approx = True
            if a >= s_ms:
                in_mixed = (in_mixed[0], in_mixed[1] + 1) if in_mixed else (last_def, 1)
        elif st in (0, 1):
            if in_mixed is not None:
                starts += mixed_starts(*in_mixed, st)
                in_mixed = None
            elif last_def == 0 and st == 1 and a >= s_ms:
                starts += 1
            last_def = st
        if inside:
            code = 2 if st == "m" else st
            if seg and seg[-1][2] == code and code != 2 and seg[-1][1] == a2:
                seg[-1][1] = b2
            else:
                seg.append([a2, b2, code, round(fr, 3)])
    if in_mixed is not None:
        starts += mixed_starts(*in_mixed, 1 if in_mixed[0] == 0 else 0)
    if len(seg) > 1000:
        seg = _thin(seg, s_ms, e_ms)
    return {"seg": seg, "on_s": round(on_s), "starts": starts, "approx": approx}
