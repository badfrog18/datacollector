"""Anomalie-Erkennung je Variable (opt-in).

Der Collector lernt für jede Regel ein Tages- bzw. Wochenprofil und meldet Ausreißer über die
Benachrichtigungs-Kanäle. Bewusst ohne ML-Bibliotheken: robuste Statistik je Zeitraster.

Arten
  level   Mittelwert je Raster (15/30/60 min), z. B. Verbrauch, PV-Leistung, Temperatur.
          Optional mit Bezugsvariable: gelernt wird dann das Verhältnis Wert/Bezug
          (z. B. PV-Leistung / Einstrahlung oder String A / String B), damit Wetter keine
          Fehlalarme auslöst. Raster, in denen der Bezug unter „Bezug mindestens“ liegt, zählen nicht.
  cycles  Schaltspiele (Einschaltvorgänge) je Raster (60/120/240 min), z. B. Wärmepumpe taktet.
          „Ein“ heißt Wert > Einschaltschwelle (bei Bool: True).

Profil
  Je Raster und Tagestyp (jeder Tag gleich | Werktag/Wochenende | je Wochentag) werden die
  Rasterwerte der letzten „Lerntage“ gesammelt. Erwartung = Median, Streuung = 1,4826·MAD.
  Ausreißer: Abweichung > max(Empfindlichkeit·Streuung, Mindestabweichung). Die Mindestabweichung
  ist ohne Angabe automatisch (Verlauf: 2 % der Spannweite des Profils, Schaltspiele: max(2, k/2·√Median)),
  damit konstante Profile (Nacht, MAD = 0) nicht bei jeder Kleinigkeit melden.
  Gemeldet wird erst nach „Raster in Folge“ auffälligen Rastern, Entwarnung erst, wenn ein Raster
  wieder deutlich normal ist (unter 75 % der Schwelle). Solange zu wenig gelernt ist, meldet die Regel nichts.

Die Auswertung (Engine) ist frei von Netz und Datenbank; Uhr und Zeitzone kommen über now/time.localtime,
damit sie sich ohne laufende Verbindungen testen lässt.
"""
from __future__ import annotations

import collections
import math
import re
import statistics
import threading
import time
import uuid

from . import store

MODES = ("level", "cycles")
PROFILES = ("day", "workweek", "week")
DIRECTIONS = ("both", "high", "low")
SLOTS = {"level": (15, 30, 60), "cycles": (60, 120, 240)}
TIME_RX = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
ID_RX = re.compile(r"^[0-9A-Za-z]{1,16}$")
MAX_RULES = 50
TICK_S = 10            # Abtastung im Überwachungs-Thread
COVER = 0.5            # Anteil des Rasters mit gültigen Werten, damit das Raster zählt
REF_COVER = 0.25       # Anteil mit Bezug ≥ „Bezug mindestens“ (Verhältnis)
GO_FACTOR = 0.75       # Entwarnung unter 75 % der Schwelle
RECENT = 400           # gemerkte Rasterergebnisse (Anzeige „heute“)
LEARN_KEYS = ("vid", "mode", "ref_vid", "ref_min", "on_above", "slot_min", "profile")


# ---------------- Regeln prüfen ----------------
def _is_num(x) -> bool:
    """Endliche Zahl, auch als Text mit Komma. Bool zählt nicht, obwohl es in Python ein int ist."""
    if isinstance(x, bool):
        return False
    try:
        return math.isfinite(float(str(x).replace(",", ".")))
    except (TypeError, ValueError):
        return False


def _num(x, what, lo=None, hi=None) -> float:
    """Eingabe in eine Zahl wandeln und auf lo bis hi prüfen, sonst ValueError mit dem Feldnamen aus what."""
    if not _is_num(x):
        raise ValueError(f"{what}: keine gültige Zahl")
    v = float(str(x).replace(",", "."))
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise ValueError(f"{what}: erlaubt {lo:g} bis {hi:g}")
    return v


def _rule_id(rid) -> str:
    """ID nur aus Buchstaben/Ziffern übernehmen (steht in Adressen und Schlüsseln), sonst neu vergeben."""
    rid = str(rid or "")
    return rid if ID_RX.match(rid) else uuid.uuid4().hex[:8]


def clean_rule(r: dict) -> dict:
    """Regel aus der API prüfen und normalisieren. Wirft ValueError mit verständlichem Text."""
    name = str(r.get("name") or "").strip()[:100]
    if not name:
        raise ValueError("Name fehlt")
    mode = r.get("mode") or "level"
    if mode not in MODES:
        raise ValueError("Unbekannte Art")
    try:
        vid = int(r.get("vid"))
    except (TypeError, ValueError):
        raise ValueError("Variable fehlt")
    ref_vid = r.get("ref_vid")
    ref_vid = int(ref_vid) if mode == "level" and _is_num(ref_vid) and int(float(ref_vid)) > 0 else None
    if ref_vid == vid:
        raise ValueError("Bezugsvariable muss eine andere Variable sein")
    slot = int(_num(r.get("slot_min") or SLOTS[mode][-1 if mode == "level" else 0], "Raster"))
    if slot not in SLOTS[mode]:
        raise ValueError("Raster: erlaubt " + "/".join(map(str, SLOTS[mode])) + " min")
    prof = r.get("profile") or "day"
    if prof not in PROFILES:
        raise ValueError("Unbekanntes Profil")
    direction = r.get("direction") or ("high" if mode == "cycles" else "both")
    if direction not in DIRECTIONS:
        raise ValueError("Unbekannte Richtung")
    md = r.get("min_dev")
    md = None if md is None or str(md).strip() == "" else _num(md, "Mindestabweichung", 0, 1e15)
    wf, wt = str(r.get("window_from") or "").strip(), str(r.get("window_to") or "").strip()
    if wf or wt:
        if not (TIME_RX.match(wf) and TIME_RX.match(wt)) or wf == wt:
            raise ValueError("Zeitfenster bitte als HH:MM bis HH:MM angeben (Beginn ≠ Ende)")
    return {"id": _rule_id(r.get("id")), "name": name,
            "enabled": bool(r.get("enabled", True)), "vid": vid, "mode": mode, "ref_vid": ref_vid,
            "ref_min": _num(r.get("ref_min") or 0, "Bezug mindestens", 0, 1e15) if ref_vid else 0.0,
            "on_above": _num(r.get("on_above") or 0, "Einschaltschwelle") if mode == "cycles" else 0.0,
            "slot_min": slot, "profile": prof, "direction": direction,
            "k": _num(r.get("k") or 4, "Empfindlichkeit", 1.5, 20), "min_dev": md,
            "slots": int(_num(r.get("slots") or 2, "Raster in Folge", 1, 48)),
            "learn_days": int(_num(r.get("learn_days") or 28, "Lerntage", 7, 120)),
            "min_samples": int(_num(r.get("min_samples") or 5, "Mindestanzahl je Raster", 3, 60)),
            "window_from": wf, "window_to": wt}


def get_rules() -> list[dict]:
    """Gespeicherte Regeln (Kopie der Liste, damit Aufrufer sie ändern dürfen)."""
    return list((store.get_setting("anomaly", {}) or {}).get("rules", []))


def save_rules(rules: list[dict]):
    """Alle Regeln ersetzen; geprüft wird vorher mit clean_rule()."""
    store.set_setting("anomaly", {"rules": rules})


def learn_fp(rule: dict) -> str:
    """Fingerabdruck der Felder, die das gelernte Profil bestimmen (ändern sie sich, wird neu gelernt)."""
    return "|".join(str(rule.get(k)) for k in LEARN_KEYS)


def in_window(rule: dict, minute_of_day: int) -> bool:
    """Liegt die Minute des Tages im Zeitfenster der Regel? Ohne Zeitfenster immer; Beginn > Ende heißt über
    Mitternacht."""
    wf, wt = rule.get("window_from"), rule.get("window_to")
    if not wf or not wt:
        return True
    a, b = int(wf[:2]) * 60 + int(wf[3:]), int(wt[:2]) * 60 + int(wt[3:])
    return a <= minute_of_day < b if a < b else (minute_of_day >= a or minute_of_day < b)


# ---------------- Zeitraster ----------------
def slot_of(ts: float, slot_s: int):
    """-> (beginn_ts, tag_ordinal, wochentag, rasternr, minute_des_tages) in lokaler Zeit."""
    lt = time.localtime(ts)
    sec = lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec
    into = sec % slot_s
    day = lt.tm_year * 400 + lt.tm_yday          # nur zum Vergleichen/Altern, kein echtes Ordinal
    return int(ts) - into, day, lt.tm_wday, sec // slot_s, (sec - into) // 60


def day_type(profile: str, wday: int) -> int:
    """Tagestyp eines Wochentags (0 = Montag) im gewählten Profil. Jeder Tagestyp lernt für sich."""
    if profile == "week":
        return wday
    if profile == "workweek":
        return 1 if wday >= 5 else 0
    return 0


def day_types(profile: str) -> list[int]:
    """Alle Tagestypen eines Profils, für Lernfortschritt und Anzeige."""
    return {"day": [0], "workweek": [0, 1], "week": list(range(7))}[profile]


def _days_between(a: int, b: int) -> int:
    """Tagesabstand zweier tag-Werte aus slot_of (Jahreswechsel näherungsweise über 365)."""
    ya, da = divmod(a, 400)
    yb, db = divmod(b, 400)
    return (yb - ya) * 365 + (db - da)


# ---------------- Statistik ----------------
def robust(samples: list[float]):
    """-> (median, streuung) mit streuung = 1,4826·MAD, ersatzweise 1,2533·mittlere Abweichung."""
    med = statistics.median(samples)
    dev = [abs(x - med) for x in samples]
    s = 1.4826 * statistics.median(dev)
    if s == 0:
        s = 1.2533 * (sum(dev) / len(dev))
    return med, s


def _pct(sorted_vals, p):
    """Perzentil p (0 bis 1) einer schon sortierten Liste, ohne Interpolation."""
    if not sorted_vals:
        return 0.0
    i = min(len(sorted_vals) - 1, max(0, int(round(p * (len(sorted_vals) - 1)))))
    return sorted_vals[i]


def auto_floor(rule: dict, prof: dict, med: float) -> float:
    """Mindestabweichung, wenn der Benutzer keine angegeben hat (Herleitung im Kopf der Datei)."""
    if rule["mode"] == "cycles":
        return max(2.0, rule["k"] / 2 * math.sqrt(max(med, 0.0)))
    allv = sorted(v for lst in prof.values() for _, v in lst)
    spread = _pct(allv, 0.95) - _pct(allv, 0.05)
    return max(0.02 * spread, 1e-9)


def threshold(rule: dict, prof: dict, med: float, sigma: float) -> float:
    """Ab dieser Abweichung vom Median gilt ein Raster als auffällig. Nie 0, sonst meldet ein konstantes
    Profil jedes Rauschen."""
    floor = rule["min_dev"] if rule.get("min_dev") is not None else auto_floor(rule, prof, med)
    return max(rule["k"] * sigma, floor, 1e-9)


def _key(dt: int, slot: int) -> str:
    """Schlüssel eines Rasters im Profil: Tagestyp und Nummer im Tag."""
    return f"{dt}:{slot}"


def _round(x: float) -> float:
    """Auf 6 gültige Stellen runden, hält das gespeicherte Profil klein."""
    return float(f"{x:.6g}")


def _on(v, thr: float):
    """Ist der Wert „ein“? Bool direkt, Zahlen über der Schwelle, Texte wie on/ein. None = nicht erkennbar."""
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)) and math.isfinite(v):
        return v > thr
    if isinstance(v, str) and _is_num(v):
        return float(v.replace(",", ".")) > thr
    if isinstance(v, str) and v.strip().lower() in ("true", "on", "ein", "false", "off", "aus"):
        return v.strip().lower() in ("true", "on", "ein")
    return None


def _numval(entry):
    """Zahl aus dem Werte-Eintrag der Verbindung oder None bei Fehler, Text und NaN."""
    if not entry or entry.get("error"):
        return None
    v = entry.get("value")
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)) and math.isfinite(v):
        return float(v)
    if isinstance(v, str) and _is_num(v):
        return float(v.replace(",", "."))
    return None


# ---------------- Engine ----------------
def new_state(rule: dict) -> dict:
    """Leerer Lernzustand einer Regel. fp hält fest, für welche Einstellungen er gilt."""
    return {"fp": learn_fp(rule), "prof": {}, "active": False, "alerted": 0.0, "came": 0.0,
            "streak": 0, "last": None, "recent": []}


class Engine:
    """Zustand aller Regeln. tick() alle TICK_S Sekunden, observe() bei jedem gelesenen Wert."""

    def __init__(self, load=None, save=None):
        self.lock = threading.RLock()
        self._load = load or (lambda rid: store.get_setting(f"anomaly_state:{rid}"))
        self._save = save or (lambda rid, st: store.set_setting(f"anomaly_state:{rid}", st))
        self.st: dict[str, dict] = {}        # gespeicherter Zustand je Regel
        self.cur: dict[str, dict] = {}       # laufendes Raster (nicht gespeichert)
        self.edges: dict[str, collections.deque] = {}
        self.onstate: dict[str, bool] = {}
        self.watch: dict[int, list] = {}     # vid -> [(rid, schwelle)] für Schaltspiele

    # --- Zustand ---
    def state(self, rule: dict) -> dict:
        """Zustand einer Regel, beim ersten Zugriff aus der Datenbank. Passt der Fingerabdruck nicht mehr,
        beginnt das Lernen neu."""
        rid = rule["id"]
        s = self.st.get(rid)
        if s is None:
            s = self._load(rid) or None
            if not isinstance(s, dict) or s.get("fp") != learn_fp(rule):
                s = new_state(rule)
            s.setdefault("recent", [])
            self.st[rid] = s
        elif s.get("fp") != learn_fp(rule):
            s = self.st[rid] = new_state(rule)
            self.cur.pop(rid, None)
        return s

    def reset(self, rid: str, forget: bool = False):
        """Zustand im Speicher verwerfen; mit forget auch das gespeicherte Profil (neu lernen)."""
        with self.lock:
            self.st.pop(rid, None)
            self.cur.pop(rid, None)
            self.edges.pop(rid, None)
            self.onstate.pop(rid, None)
            if forget:
                self._save(rid, None)

    def set_rules(self, rules):
        """Beobachtete Variablen für observe() setzen (bei jedem tick und nach Änderungen)."""
        w: dict[int, list] = {}
        for r in rules:
            if r.get("enabled", True) and r["mode"] == "cycles":
                w.setdefault(r["vid"], []).append((r["id"], r.get("on_above") or 0.0))
        self.watch = w

    def active_ids(self) -> dict:
        """Regeln mit offenem Alarm und Zeit der letzten Meldung."""
        return {rid: s.get("alerted", 0) for rid, s in self.st.items() if s.get("active")}

    # --- Schaltspiele: jeder gelesene Wert (aus den Verbindungs-Threads) ---
    def observe(self, vid, value, ts):
        lst = self.watch.get(vid)
        if not lst:
            return
        with self.lock:
            for rid, thr in lst:
                on = _on(value, thr)
                if on is None:
                    continue
                prev = self.onstate.get(rid)
                self.onstate[rid] = on
                if prev is False and on:
                    dq = self.edges.setdefault(rid, collections.deque(maxlen=20000))
                    dq.append(ts)

    # --- Auswertung ---
    def tick(self, rules, values, running, now, repeat_s=0.0):
        """values: {vid: eintrag}, running: vids laufender Verbindungen.

        Liefert Ereignisse [(art, regel, info)] mit art in come, go, window, repeat.
        """
        events = []
        with self.lock:
            self.set_rules(rules)
            ids = {r["id"] for r in rules}
            for rid in list(self.st):
                if rid not in ids:
                    self.reset(rid)
            for r in rules:
                if not r.get("enabled", True):
                    if r["id"] in self.st and self.st[r["id"]].get("active"):
                        self.st[r["id"]].update(active=False, streak=0)
                        self._save(r["id"], self.st[r["id"]])
                    self.cur.pop(r["id"], None)
                    continue
                events += self._tick_rule(r, values, running, now, repeat_s)
        return events

    def _tick_rule(self, r, values, running, now, repeat_s):
        rid, slot_s = r["id"], r["slot_min"] * 60
        s = self.state(r)
        t0, day, wday, slot, mod = slot_of(now, slot_s)
        c = self.cur.get(rid)
        events = []
        if c is not None and c["t0"] != t0:
            events += self._finish(r, s, c, t0, now)
            c = None
        if c is None:
            c = self.cur[rid] = {"t0": t0, "day": day, "wday": wday, "slot": slot, "mod": mod,
                                 "cov": 0.0, "n": 0, "sv": 0.0, "covr": 0.0, "svr": 0.0, "sr": 0.0, "lt": None}
        # Abdeckung als Zeit seit dem letzten Tick (höchstens 3 Ticks), Ticks können sich verzögern
        dt_s = TICK_S if c["lt"] is None else max(0.0, min(now - c["lt"], 3 * TICK_S))
        c["lt"] = now
        if r["vid"] in running:
            v = _numval(values.get(r["vid"]))
            if v is not None:
                c["cov"] += dt_s
                c["n"] += 1
                c["sv"] += v
                if r.get("ref_vid"):
                    ref = _numval(values.get(r["ref_vid"])) if r["ref_vid"] in running else None
                    if ref is not None and abs(ref) >= max(r.get("ref_min") or 0.0, 1e-12):
                        c["covr"] += dt_s
                        c["svr"] += v
                        c["sr"] += ref
        if s.get("active") and repeat_s and now - s.get("alerted", 0) >= repeat_s:
            s["alerted"] = now
            events.append(("repeat", r, dict(s.get("last") or {}, minutes=int((now - s.get("came", now)) // 60))))
        return events

    def quantity(self, r, c, end):
        """Rasterwert des abgeschlossenen Rasters oder None (zu wenig Daten)."""
        slot_s = r["slot_min"] * 60
        span = max(1.0, min(slot_s, end - c["t0"]))
        if c["cov"] < COVER * span:
            return None
        if r["mode"] == "cycles":
            dq = self.edges.get(r["id"]) or ()
            n = sum(1 for t in dq if c["t0"] <= t < end)
            while dq and dq[0] < c["t0"]:
                dq.popleft()
            return float(n)
        if r.get("ref_vid"):
            if c["covr"] < REF_COVER * span or c["sr"] == 0:
                return None
            return c["svr"] / c["sr"]
        return c["sv"] / c["n"]

    def _finish(self, r, s, c, next_t0, now):
        """Abgeschlossenes Raster bewerten, danach ins Profil aufnehmen und speichern. Die Reihenfolge ist
        wichtig: sonst würde ein Ausreißer schon mit sich selbst verglichen."""
        q = self.quantity(r, c, next_t0)
        dt = day_type(r["profile"], c["wday"])
        key = _key(dt, c["slot"])
        res = self.judge(r, s, key, q)
        res.update(ts=c["t0"])
        events = []
        if not in_window(r, c["mod"]):
            res["state"] = "window"
            if s.get("active"):
                events.append(("window", r, dict(res, minutes=int((now - s.get("came", now)) // 60))))
            s.update(active=False, streak=0)
        elif res["state"] in ("anomal", "ok"):
            if res["state"] == "anomal":
                s["streak"] = s.get("streak", 0) + 1
                if not s.get("active") and s["streak"] >= r["slots"]:
                    s.update(active=True, alerted=now, came=c["t0"] - (r["slots"] - 1) * r["slot_min"] * 60)
                    events.append(("come", r, dict(res, minutes=0)))
            elif res.get("calm"):
                if s.get("active"):
                    events.append(("go", r, dict(res, minutes=int((now - s.get("came", now)) // 60))))
                s.update(active=False, streak=0)
        # lernen (immer, auch außerhalb des Zeitfensters und bei Ausreißern: robuste Statistik)
        if q is not None:
            lst = s["prof"].setdefault(key, [])
            lst.append([c["day"], _round(q)])
            s["prof"][key] = [x for x in lst if _days_between(x[0], c["day"]) < r["learn_days"]][-(r["learn_days"] + 2):]
        s["last"] = res
        s["recent"] = (s.get("recent") or [])[-(RECENT - 1):] + [[c["t0"], res.get("q"), res["state"]]]
        self._save(r["id"], s)
        return events

    def judge(self, r, s, key, q) -> dict:
        """Rasterwert q mit dem Gelernten vergleichen. state: nodata, learning, anomal oder ok; calm =
        deutlich normal, erst dann gibt es Entwarnung."""
        samples = [v for _, v in s["prof"].get(key, [])]
        out = {"q": None if q is None else _round(q), "n": len(samples)}
        if q is None:
            out["state"] = "nodata"
            return out
        if len(samples) < r["min_samples"]:
            out["state"] = "learning"
            return out
        med, sigma = robust(samples)
        th = threshold(r, s["prof"], med, sigma)
        dev = q - med
        out.update(med=_round(med), th=_round(th), dev=_round(dev), z=round(dev / sigma, 1) if sigma > 0 else None)
        d = r["direction"]
        hit = (dev > th and d in ("both", "high")) or (-dev > th and d in ("both", "low"))
        if hit:
            out["state"] = "anomal"
        else:
            out["state"] = "ok"
            rel = dev if d == "high" else (-dev if d == "low" else abs(dev))
            out["calm"] = rel <= GO_FACTOR * th
        return out

    # --- Anzeige ---
    def learn_pct(self, r, s) -> int:
        slot_s = r["slot_min"] * 60
        n = 86400 // slot_s
        keys = [_key(dt, i) for dt in day_types(r["profile"]) for i in range(n)
                if in_window(r, i * slot_s // 60)]
        if not keys:
            return 0
        ok = sum(min(1.0, len(s["prof"].get(k, [])) / r["min_samples"]) for k in keys)
        return int(100 * ok / len(keys))

    def snapshot(self, rules, now):
        """Stand je Regel für die Oberfläche: Status, Lernfortschritt und der Wert des laufenden Rasters."""
        out = {}
        with self.lock:
            for r in rules:
                if not r.get("enabled", True):
                    out[r["id"]] = {"status": "aus"}
                    continue
                s = self.state(r)
                c = self.cur.get(r["id"])
                pct = self.learn_pct(r, s)
                last = s.get("last") or {}
                if s.get("active"):
                    st = "Alarm"
                elif last.get("state") == "anomal":
                    st = "auffällig"
                elif pct < 100 and last.get("state") in (None, "learning"):
                    st = "lernt"
                elif last.get("state") == "nodata":
                    st = "kein Wert"
                elif last.get("state") == "window":
                    st = "außerhalb Zeitfenster"
                else:
                    st = "ok" if last else "lernt"
                cur = None
                if c is not None:
                    if r["mode"] == "cycles":
                        q = float(sum(1 for t in (self.edges.get(r["id"]) or ()) if t >= c["t0"]))
                    elif r.get("ref_vid"):
                        q = c["svr"] / c["sr"] if c["sr"] else None
                    else:
                        q = c["sv"] / c["n"] if c["n"] else None
                    cur = {"ts": c["t0"], "q": None if q is None else _round(q)}
                out[r["id"]] = {"status": st, "learn_pct": pct, "last": last, "cur": cur, "streak": s.get("streak", 0),
                               "came": s.get("came") if s.get("active") else None}
        return out

    def profile(self, r, now) -> dict:
        """Profil des heutigen Tagestyps: je Raster Erwartung und Schwelle, dazu die heutigen Rasterwerte."""
        with self.lock:
            s = self.state(r)
            slot_s = r["slot_min"] * 60
            t0, day, wday, _, _ = slot_of(now, slot_s)
            dt = day_type(r["profile"], wday)
            n = 86400 // slot_s
            rows = []
            for i in range(n):
                smp = [v for _, v in s["prof"].get(_key(dt, i), [])]
                if len(smp) >= max(1, r["min_samples"]):
                    med, sigma = robust(smp)
                    th = threshold(r, s["prof"], med, sigma)
                    rows.append([i * slot_s // 60, _round(med), _round(th), len(smp)])
                else:
                    rows.append([i * slot_s // 60, None, None, len(smp)])
            today = []
            for ts, q, st in s.get("recent") or []:
                b = slot_of(ts, slot_s)
                if b[1] == day:
                    today.append([b[4], q, st])
            return {"slot_min": r["slot_min"], "day_type": dt, "rows": rows, "today": today}

    def learn_history(self, r, series, ref=None, bucket_s=None, now=None):
        """Profil aus der Datenbank anlernen (ersetzt das bisherige).

        series/ref: [[ts_ms, wert], ...] (aggregiert je Raster bzw. für Schaltspiele je Minute, Maximum).
        Liefert die Anzahl gelernter Rasterwerte.
        """
        now = time.time() if now is None else now
        slot_s = r["slot_min"] * 60
        cur_t0 = slot_of(now, slot_s)[0]
        vals: dict[int, tuple] = {}           # t0 -> (tag, wochentag, raster, wert)
        if r["mode"] == "cycles":
            step = bucket_s or 60
            counts: dict[int, list] = {}      # t0 -> [schaltspiele, abgedeckte sekunden, info]
            prev = None
            for ts_ms, v in series:
                ts = ts_ms / 1000
                on = _on(v, r.get("on_above") or 0.0)
                if on is None:
                    continue
                if prev is not None and ts - prev[0] <= 6 * 3600:
                    # Abdeckung: Zeit zwischen zwei Punkten den Rastern zuschlagen
                    t = prev[0]
                    while t < ts:
                        b = slot_of(t, slot_s)
                        nxt = min(ts, b[0] + slot_s)
                        e = counts.setdefault(b[0], [0, 0.0, b])
                        e[1] += nxt - t
                        t = nxt
                    if not prev[1] and on:
                        b = slot_of(ts, slot_s)
                        counts.setdefault(b[0], [0, 0.0, b])[0] += 1
                prev = (ts, on)
            if prev is not None:
                b = slot_of(prev[0], slot_s)
                counts.setdefault(b[0], [0, 0.0, b])[1] += step
            for t0, (n, cov, b) in counts.items():
                if cov >= COVER * slot_s and t0 < cur_t0:
                    vals[t0] = (b[1], b[2], b[3], b[4], float(n))
        else:
            refm = {}
            if ref is not None:
                for ts_ms, v in ref:
                    if _is_num(v):
                        refm[slot_of(ts_ms / 1000, slot_s)[0]] = float(v)
            for ts_ms, v in series:
                if not _is_num(v):
                    continue
                b = slot_of(ts_ms / 1000, slot_s)
                if b[0] >= cur_t0:
                    continue
                v = float(v)
                if r.get("ref_vid"):
                    rv = refm.get(b[0])
                    if rv is None or abs(rv) < max(r.get("ref_min") or 0.0, 1e-12):
                        continue
                    v = v / rv
                vals[b[0]] = (b[1], b[2], b[3], b[4], v)
        with self.lock:
            s = self.state(r)
            today = slot_of(now, slot_s)[1]
            prof: dict[str, list] = {}
            for t0 in sorted(vals):
                day, wday, slot, _mod, v = vals[t0]
                if _days_between(day, today) >= r["learn_days"]:
                    continue
                prof.setdefault(_key(day_type(r["profile"], wday), slot), []).append([day, _round(v)])
            s["prof"] = prof
            s.update(streak=0, last=None)
            self._save(r["id"], s)
            return sum(len(x) for x in prof.values())


# ---------------- Meldungstexte (deutsch, Übersetzung über i18n.tr) ----------------
def fmt(v) -> str:
    if v is None:
        return "–"
    if isinstance(v, float):
        return f"{v:.4g}"
    return str(v)


def _what(rule, var_name, unit, ref_name):
    """Beschreibung der überwachten Größe für die Meldung."""
    if rule["mode"] == "cycles":
        return f"{var_name}: Schaltspiele je {rule['slot_min']} min"
    if rule.get("ref_vid"):
        return f"{var_name} / {ref_name}"
    return var_name + (f" [{unit}]" if unit else "")


def message(kind: str, rule: dict, info: dict, var_name: str, host: str, unit: str = "", ref_name: str = ""):
    """Titel und Text der Benachrichtigung. kind: come, repeat, go oder window (Zeitfenster vorbei)."""
    what = _what(rule, var_name, unit, ref_name)
    val = f"{fmt(info.get('q'))}, üblich {fmt(info.get('med'))} ± {fmt(info.get('th'))}"
    if kind in ("come", "repeat"):
        title = f"🔍 Datencollector: {rule['name']}"
        lines = [f"{what}: ungewöhnlicher Verlauf", f"Wert {val}"]
        if kind == "repeat":
            lines.append(f"seit ca. {info.get('minutes', 0)} min")
    else:
        title = f"✅ Datencollector: {rule['name']} beendet"
        if kind == "window":
            lines = ["Zeitfenster vorbei, Überwachung bis zum nächsten Zeitfenster pausiert."]
        else:
            lines = [f"{what}: wieder im üblichen Bereich", f"Wert {val}"]
        lines.append(f"Dauer ca. {info.get('minutes', 0)} min")
    lines.append(f"Rechner: {host}")
    return title, "\n".join(lines)
