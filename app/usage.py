"""Auslastung der Datenbanken: belegter Speicher, Grenze, Wachstum und Schätzung, wann die Datenbank voll ist.

Ein eigener Thread fragt jede aktive Datenbank alle 10 Minuten nach ihrer Größe (Target.size(), eine kurze Abfrage der
Systemtabellen, eigene Verbindung). Schreibt ein Ziel gerade nicht, wird es nicht zusätzlich belastet. Fehlt das Recht
oder kennt die Datenbank ihre Größe nicht, steht der Grund in "error"; Schreiben, Zustand und Alarme bleiben davon
unberührt. Für das Wachstum wird stündlich ein Messpunkt gespeichert (settings "usage:<tid>").
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time

from . import store

log = logging.getLogger(__name__)
START_DELAY_S = 15
TICK_S = 10
EVERY_S = 600             # Größe so oft abfragen
RETRY_S = 3600            # nach einem Fehler (Recht fehlt, nicht unterstützt) seltener
SAMPLE_S = 3600           # Messpunkt für das Wachstum
WINDOW_S = 7 * 86400      # Wachstum aus den letzten 7 Tagen
MIN_SPAN_S = 86400        # vorher keine Schätzung
MAX_DAYS = 3650           # weiter reicht die Schätzung nicht
QUERY_TIMEOUT_S = 10

_lock = threading.Lock()
_state: dict[int, dict] = {}   # tid -> {"loc", "next", "used", "limit", "limit_kind", "at", "error", "samples"}
_stop = threading.Event()
_wake = threading.Event()
_thread: threading.Thread | None = None


def _key(tid) -> str:
    """Einstellung mit den Messungen eines Ziels."""
    return f"usage:{int(tid)}"


def _loc(t: dict) -> str:
    """Kennung des Speicherorts: zeigt das Ziel auf eine andere Datenbank, beginnt die Aufzeichnung neu."""
    p = t.get("params") or {}
    ks = ("url", "org", "bucket", "host", "port", "instance", "database", "file")
    return hashlib.sha256(json.dumps([t["type"], *(str(p.get(k) or "") for k in ks)]).encode()).hexdigest()[:16]


def growth_per_day(samples: list) -> float | None:
    """Bytes je Tag (Ausgleichsgerade); None = Zeitraum noch zu kurz."""
    if len(samples) < 3 or samples[-1][0] - samples[0][0] < MIN_SPAN_S:
        return None
    n = len(samples)
    mt, mv = sum(s[0] for s in samples) / n, sum(s[1] for s in samples) / n
    var = sum((s[0] - mt) ** 2 for s in samples)
    return sum((s[0] - mt) * (s[1] - mv) for s in samples) / var * 86400 if var else None


def _load(t: dict) -> dict:
    """Zustand im Speicher; beim ersten Zugriff Messpunkte aus der Konfig-DB. Aufruf nur mit _lock."""
    loc = _loc(t)
    st = _state.get(t["id"])
    if st is None or st["loc"] != loc:
        saved = store.get_setting(_key(t["id"]), None) or {}
        st = _state[t["id"]] = {"loc": loc, "next": 0.0, "used": None, "limit": None, "limit_kind": None, "at": None,
                                "error": None, "samples": saved.get("samples", []) if saved.get("loc") == loc else []}
    return st


def measure(t: dict):
    """Größe einer Datenbank abfragen und merken (blockiert höchstens so lange wie die Zeitgrenzen des Ziels)."""
    from . import diag
    from .targets import TARGET_TYPES, SizeUnavailable
    with _lock:
        st = _load(t)
    res = err = None
    tgt = None
    try:
        tgt = TARGET_TYPES[t["type"]](t["params"])
        tgt.read_timeout_s = QUERY_TIMEOUT_S
        res = tgt.size()
    except SizeUnavailable as e:
        err = str(e)
    except Exception as e:
        line = str(e).splitlines()[0] if str(e) else ""
        err = f"Größe nicht abrufbar: {diag.redact(f'{type(e).__name__}: {line}')[:300]}"
    finally:
        if tgt is not None:
            tgt.close()
    now = time.time()
    save = None
    with _lock:
        if _state.get(t["id"]) is not st:   # inzwischen gelöscht oder geändert
            return
        if err is not None:
            if st["error"] != err:
                log.info("[%s] Datenbankgröße: %s", t["name"], err)
            st.update(error=err, next=now + RETRY_S)
            return
        st.update(used=int(res["used"]), limit=res.get("limit"), limit_kind=res.get("limit_kind"), at=now, error=None,
                  next=now + EVERY_S)
        s = [x for x in st["samples"] if now - WINDOW_S <= x[0] <= now]   # Zukunft: Uhr wurde zurückgestellt
        if not s or now - s[-1][0] >= SAMPLE_S:
            s.append([int(now), st["used"]])
            save = {"loc": st["loc"], "samples": s}
        st["samples"] = s
    if save:
        store.set_setting(_key(t["id"]), save)


def info(t: dict) -> dict | None:
    """Auslastung für Oberfläche, API, MCP und Metriken (nur aus dem Speicher, fragt die Datenbank nicht)."""
    if not t.get("enabled"):
        return None
    with _lock:
        st = dict(_load(t))
    used, limit = st["used"], st["limit"]
    grow = growth_per_day(st["samples"]) if used is not None else None
    days = None
    if grow and grow > 0 and limit:
        days = max(0.0, (limit - used) / grow)
        days = round(days, 1) if days <= MAX_DAYS else None
    return {"size_bytes": used, "limit_bytes": limit, "limit_kind": st["limit_kind"],
            "size_pct": round(min(100.0, 100 * used / limit), 1) if used is not None and limit else None,
            "growth_bytes_day": None if grow is None else round(grow), "full_in_days": days,
            "measured_at": st["at"], "error": st["error"]}


FULL = {"edition": "Am Limit der Express Edition nimmt der SQL Server keine neuen Werte mehr an.",
        "files": "Ist die Höchstgröße der Datenbankdateien erreicht, nimmt der SQL Server keine neuen Werte mehr an.",
        "disk": "Reicht der freie Speicherplatz auf dem Datenträger nicht mehr, werden die ältesten Werte gelöscht."}
HYST_PCT = 2   # Entwarnung erst so viele Prozentpunkte unter der Schwelle


def full_state(name: str, u: dict | None, warn_pct: float, active: bool) -> tuple | None:
    """Zustand „fast voll“ für die Benachrichtigung (siehe notify.Monitor) oder None, wenn nicht zu überwachen.
    Die eingestellte Höchstgröße der internen Datenbank zählt nicht: dort bleibt die Datei planmäßig bei 90–100 %,
    weil der Collector die ältesten Werte löscht."""
    if not warn_pct or not u or u.get("size_pct") is None or u.get("limit_kind") not in FULL:
        return None
    pct = u["size_pct"]
    gb = 1024 ** 3
    level = f"Datenbank „{name}“ ist zu {pct:.0f} % belegt ({u['size_bytes'] / gb:.1f} von {u['limit_bytes'] / gb:.1f} GB)."
    lines = [level, FULL[u["limit_kind"]]]
    d = u.get("full_in_days")
    if d is not None:
        lines.insert(1, "Voll in weniger als 1 Tag" if d < 1 else f"Voll in ca. {d:.0f} Tagen")
    title = f"Datenbank „{name}“ fast voll"
    # Name wie bei „Puffer für …“: die Android-App hängt „gestört“ an
    return (f"Speicherplatz für „{name}“", pct >= (warn_pct - HYST_PCT if active else warn_pct), " ".join(lines),
            {"title": title, "body": "\n".join(lines), "ok_title": f"Datenbank „{name}“ hat wieder Platz", "ok_body": level})


def refresh(tid):
    """Einstellungen geändert: Größe gleich neu abfragen."""
    with _lock:
        if int(tid) in _state:
            _state[int(tid)]["next"] = 0.0
    _wake.set()


def forget(tid):
    """Messungen eines gelöschten Ziels entfernen."""
    with _lock:
        _state.pop(int(tid), None)
    store.set_setting(_key(tid), None)


def _due(t: dict, now: float) -> bool:
    """Ist die nächste Messung dran?"""
    from .targets import targets
    if not t.get("enabled"):
        return False
    w = targets.workers.get(t["id"])
    if w is None or w.status.get("ok") is False:   # gestört: keine zusätzlichen Anmeldeversuche
        return False
    with _lock:
        return now >= _load(t)["next"]


def _loop():
    """Thread: misst die fälligen Ziele nacheinander."""
    _wake.wait(START_DELAY_S)
    while not _stop.is_set():
        _wake.clear()
        try:
            for t in store.list_targets():
                if _stop.is_set():
                    break
                if _due(t, time.time()):
                    measure(t)
        except Exception as e:   # z. B. Konfig-DB gesperrt
            log.debug("Datenbankgröße: %s", e)
        _wake.wait(TICK_S)


def start():
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _wake.clear()
    _thread = threading.Thread(target=_loop, name="usage", daemon=True)
    _thread.start()


def stop():
    _stop.set()
    _wake.set()
