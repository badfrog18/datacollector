"""Grenzwert-Alarme je Variable.

Eine Regel überwacht den aktuellen (skalierten) Wert einer Variable:
  >  / <      über / unter Grenzwert, mit Hysterese (Alarm geht erst, wenn der Wert
               den Grenzwert um die Hysterese wieder unter- bzw. überschreitet)
  =  / !=     gleich / ungleich (Zahl oder Text, ohne Hysterese)
  stale       seit „Verzögerung“ Minuten kein gültiger neuer Wert
Verzögerung: die Bedingung muss so lange ununterbrochen anstehen, bevor gemeldet wird.
Zeitfenster (optional, HH:MM–HH:MM, auch über Mitternacht): nur darin wird geprüft.
Gemeldet wird beim Kommen und beim Gehen (Gehen nur, wenn „Entwarnung“ aktiv ist),
dazwischen höchstens als Erinnerung im Abstand der allgemeinen Einstellung.

Die Auswertung (AlarmEngine.evaluate) ist bewusst frei von Ein-/Ausgabe und Uhr,
damit sie sich ohne laufende Verbindungen testen lässt.
"""
from __future__ import annotations

import math
import re
import uuid

from . import store

OPS = (">", "<", "=", "!=", "stale")
TIME_RX = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
ID_RX = re.compile(r"^[0-9A-Za-z]{1,16}$")
MAX_RULES = 200


# ---------------- Regeln prüfen ----------------
def _rule_id(rid) -> str:
    """ID nur aus Buchstaben/Ziffern übernehmen (steht in Adressen und Schlüsseln), sonst neu vergeben."""
    rid = str(rid or "")
    return rid if ID_RX.match(rid) else uuid.uuid4().hex[:8]


def clean_rule(r: dict) -> dict:
    """Regel aus der API prüfen und normalisieren. Wirft ValueError mit verständlichem Text."""
    name = str(r.get("name") or "").strip()[:100]
    if not name:
        raise ValueError("Name fehlt")
    op = r.get("op")
    if op not in OPS:
        raise ValueError("Unbekannte Bedingung")
    try:
        vid = int(r.get("vid"))
    except (TypeError, ValueError):
        raise ValueError("Variable fehlt")
    limit = r.get("limit")
    if op in (">", "<"):
        limit = _num(limit, "Grenzwert")
    elif op in ("=", "!="):
        if limit is None or str(limit).strip() == "":
            raise ValueError("Grenzwert fehlt")
        limit = _num(limit, "Grenzwert") if _is_num(limit) else str(limit).strip()[:200]
    else:
        limit = None
    hyst = _num(r.get("hyst") or 0, "Hysterese")
    delay = _num(r.get("delay_min") or 0, "Verzögerung")
    if hyst < 0 or delay < 0:
        raise ValueError("Hysterese und Verzögerung dürfen nicht negativ sein")
    if op == "stale" and delay <= 0:
        raise ValueError("Bei „kein neuer Wert“ bitte eine Verzögerung in Minuten angeben")
    wf, wt = (str(r.get("window_from") or "").strip(), str(r.get("window_to") or "").strip())
    if wf or wt:
        if not (TIME_RX.match(wf) and TIME_RX.match(wt)) or wf == wt:
            raise ValueError("Zeitfenster bitte als HH:MM bis HH:MM angeben (Beginn ≠ Ende)")
    return {"id": _rule_id(r.get("id")), "name": name,
            "enabled": bool(r.get("enabled", True)), "vid": vid, "op": op, "limit": limit,
            "hyst": hyst if op in (">", "<") else 0, "delay_min": delay, "window_from": wf, "window_to": wt}


def _is_num(x) -> bool:
    """Endliche Zahl, auch als Text mit Komma („21,5“). Bool zählt nicht, obwohl es in Python ein int ist."""
    if isinstance(x, bool):
        return False
    try:
        return math.isfinite(float(str(x).replace(",", ".")))
    except (TypeError, ValueError, OverflowError):
        return False


def _num(x, what) -> float:
    """Eingabe in eine Zahl wandeln, sonst ValueError mit dem Feldnamen aus what."""
    if not _is_num(x):
        raise ValueError(f"{what}: keine gültige Zahl")
    return float(str(x).replace(",", "."))


def in_window(rule: dict, minute_of_day: int) -> bool:
    """Liegt die Minute des Tages im Zeitfenster der Regel? Ohne Zeitfenster immer; Beginn > Ende heißt über
    Mitternacht."""
    wf, wt = rule.get("window_from"), rule.get("window_to")
    if not wf or not wt:
        return True
    a = int(wf[:2]) * 60 + int(wf[3:])
    b = int(wt[:2]) * 60 + int(wt[3:])
    return a <= minute_of_day < b if a < b else (minute_of_day >= a or minute_of_day < b)


def fmt(v) -> str:
    """Wert für Meldungen kurz darstellen (6 gültige Stellen, Bool als 1/0)."""
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, float):
        return f"{v:.6g}"
    return str(v)


def _u(unit: str) -> str:
    """Einheit mit Leerzeichen davor, leer wenn es keine gibt."""
    return f" {unit}" if unit else ""


def describe(rule: dict, unit: str = "") -> str:
    """Bedingung als kurzer Text, z. B. „< 50 W (Hysterese 10 W)“."""
    op = rule["op"]
    if op == "stale":
        return f"kein neuer Wert seit {fmt(rule['delay_min'])} min"
    num = _is_num(rule["limit"])
    s = f"{op} {fmt(rule['limit'])}{_u(unit) if num else ''}"
    if rule.get("hyst"):
        s += f" (Hysterese {fmt(rule['hyst'])}{_u(unit)})"
    return s


def get_rules() -> list[dict]:
    """Gespeicherte Regeln (Kopie der Liste, damit Aufrufer sie ändern dürfen)."""
    return list((store.get_setting("alarms", {}) or {}).get("rules", []))


def save_rules(rules: list[dict]):
    """Alle Regeln ersetzen; geprüft wird vorher mit clean_rule()."""
    store.set_setting("alarms", {"rules": rules})


# ---------------- Auswertung ----------------
def _value(entry):
    """Gültiger Einzelwert aus dem Werte-Eintrag der Verbindung oder None."""
    if not entry or entry.get("error"):
        return None
    v = entry.get("value")
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        try:
            return v if math.isfinite(v) else None
        except OverflowError:   # Ganzzahl größer als jede Gleitkommazahl
            return None
    if isinstance(v, str):
        return v
    return None


def _cond(rule, v, active):
    """True = Alarmbedingung erfüllt, None = nicht auswertbar."""
    op, lim = rule["op"], rule["limit"]
    num = isinstance(v, (int, float))
    if op in (">", "<"):
        if not num:
            return None
        h = rule.get("hyst") or 0
        if op == ">":
            return v > lim - h if active else v > lim
        return v < lim + h if active else v < lim
    if isinstance(lim, (int, float)):
        if not num:
            if not _is_num(v):
                return None
            v = float(str(v).replace(",", "."))
        eq = abs(v - lim) < 1e-9
    else:
        eq = str(v).strip() == lim
    return eq if op == "=" else not eq


class AlarmEngine:
    """Zustand aller Regeln und die Entscheidung, wann ein Alarm kommt, geht oder erinnert."""

    def __init__(self, active: dict | None = None):
        # Zustand je Regel-ID: since (Bedingung erfüllt seit), active, alerted (letzte Meldung),
        # last_ok (letzter gültiger Wert, für stale), value, status
        self.st: dict[str, dict] = {}
        for rid, t in (active or {}).items():   # nach Neustart: offene Alarme nicht erneut melden
            t = float(t or 0)
            self.st[rid] = {"since": None, "active": True, "alerted": t, "came": t, "last_ok": None}

    def reset(self, rid: str):
        """Zustand einer Regel vergessen, z. B. nachdem sie geändert wurde."""
        self.st.pop(rid, None)

    def active_ids(self) -> dict:
        """Offene Alarme mit Zeit der letzten Meldung. Der Monitor speichert sie, damit ein Neustart sie
        nicht erneut meldet."""
        return {rid: s["alerted"] for rid, s in self.st.items() if s.get("active")}

    def evaluate(self, rules, values, running, now, minute_of_day, repeat_s=0):
        """values: {vid: eintrag}, running: Menge der vids, deren Verbindung läuft.

        Liefert Ereignisse [(art, regel, wert, dauer_min)] mit art in come, go, window, repeat.
        """
        events = []
        ids = {r["id"] for r in rules}
        for rid in list(self.st):
            if rid not in ids:
                self.st.pop(rid)
        for r in rules:
            s = self.st.setdefault(r["id"], {"since": None, "active": False, "alerted": 0.0, "last_ok": None})
            if not r.get("enabled", True):
                self.st[r["id"]] = {"since": None, "active": False, "alerted": 0.0, "last_ok": None, "status": "aus"}
                continue
            entry = values.get(r["vid"])
            v = _value(entry)
            s["value"] = v
            if v is not None:
                ts = entry.get("ts")
                s["last_ok"] = max(s.get("last_ok") or 0.0, float(now if ts is None else ts))
            if not in_window(r, minute_of_day):
                if s["active"]:
                    events.append(("window", r, v, self._dur(s, now)))
                s.update(since=None, active=False, status="außerhalb Zeitfenster")
                continue
            if r["vid"] not in running:
                s["status"] = "Verbindung gestoppt"
                continue   # Verbindungsausfälle meldet die Verbindungsüberwachung
            if r["op"] == "stale":
                if s["last_ok"] is None:
                    s["last_ok"] = now      # Zählung beginnt mit der ersten Prüfung
                cond = now - s["last_ok"] >= r["delay_min"] * 60
                delay = 0
            else:
                cond = None if v is None else _cond(r, v, s["active"])
                delay = r["delay_min"] * 60
            if cond is None:
                s["status"] = "kein Wert"
                continue
            if cond:
                if s["since"] is None:
                    s["since"] = now
                if not s["active"] and now - s["since"] >= delay:
                    s.update(active=True, alerted=now, came=s["since"])
                    events.append(("come", r, v, 0))
                elif s["active"] and repeat_s and now - s["alerted"] >= repeat_s:
                    s["alerted"] = now
                    events.append(("repeat", r, v, self._dur(s, now)))
                s["status"] = "Alarm" if s["active"] else "verzögert"
            else:
                if s["active"]:
                    events.append(("go", r, v, self._dur(s, now)))
                s.update(since=None, active=False, status="ok")
        return events

    @staticmethod
    def _dur(s, now) -> int:
        """Dauer des Alarms in vollen Minuten, gerechnet ab dem Beginn der Bedingung (nicht ab der Meldung)."""
        return int(max(0.0, now - (s.get("came") or now)) // 60)

    def snapshot(self, now):
        """Stand je Regel für die Anzeige in der Oberfläche."""
        return {rid: {"status": s.get("status", "–"), "value": s.get("value"),
                      "since_min": round((now - s["since"]) / 60, 1) if s.get("since") else None,
                      "came": s.get("came") if s.get("active") else None}
                for rid, s in self.st.items()}


# ---------------- Meldungstexte (deutsch, Übersetzung über i18n.tr) ----------------
def message(kind: str, rule: dict, value, var_name: str, host: str, minutes: int = 0, unit: str = ""):
    """Titel und Text der Benachrichtigung. kind: come, repeat, go oder window (Zeitfenster vorbei)."""
    val = "–" if value is None else fmt(value) + (_u(unit) if _is_num(value) else "")
    if kind in ("come", "repeat"):
        title = f"🔔 Datencollector: {rule['name']}"
        if rule["op"] == "stale":
            line = f"{var_name}: kein neuer Wert seit {fmt(rule['delay_min'])} min"
        else:
            line = f"{var_name} = {val} (Bedingung: {describe(rule, unit)})"
        if kind == "repeat":
            line += f"\nseit ca. {minutes} min"
        return title, f"{line}\nRechner: {host}"
    title = f"✅ Datencollector: {rule['name']} beendet"
    if kind == "window":
        line = "Zeitfenster vorbei, Überwachung bis zum nächsten Zeitfenster pausiert."
    elif rule["op"] == "stale":
        line = f"{var_name} liefert wieder Werte."
    else:
        line = f"{var_name} = {val}, wieder im Normalbereich."
    return title, f"{line}\nDauer ca. {minutes} min\nRechner: {host}"
