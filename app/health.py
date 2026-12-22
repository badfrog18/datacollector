"""Gesundheitszustand (/health) und Prometheus-Metriken (/metrics).

Bewertung je Bestandteil: ok / degraded / fail.
- Verbindung (nur laufende): Fehler beim Verbinden/Lesen = fail, einzelne Variablen mit Fehler = degraded.
- Datenbank (nur aktive): Schreibfehler = fail, Puffer ab 80 % = degraded.
- Gesamt: fail, wenn alle aktiven Datenbanken oder alle laufenden Verbindungen fail sind; sonst degraded,
  sobald irgendein Bestandteil nicht ok ist; Datenordner mit weniger als 200 MB frei = degraded.

Die Antworten enthalten keine Fehlertexte, Adressen oder Parameter, nur Namen, Typ und Zustand.
Zugriff auf Details und Metriken: Einstellung "monitoring" (access = "token" oder "open").
"""
import hashlib
import hmac
import os
import secrets

from . import store

LEVEL = {"ok": 0, "degraded": 1, "fail": 2}
BUFFER_WARN_PCT = 80
DISK_WARN_MB = 200
ENV_TOKEN = "MONITORING_TOKEN"


# ---------- Zugriff ----------
def settings() -> dict:
    s = store.get_setting("monitoring", {}) or {}
    return {"access": s.get("access") if s.get("access") in ("token", "open") else "token",
            "token_hash": s.get("token_hash") or "", "token_hint": s.get("token_hint") or "",
            "env_token": bool(os.environ.get(ENV_TOKEN, "").strip())}


def public_settings() -> dict:
    """Einstellungen für die Oberfläche, ohne den Hash des Tokens."""
    s = settings()
    return {"access": s["access"], "token_set": bool(s["token_hash"]), "token_hint": s["token_hint"],
            "env_token": s["env_token"]}


def set_access(access: str):
    """Zugang festlegen: „token“ oder „open“ (ohne Anmeldung)."""
    if access not in ("token", "open"):
        raise ValueError("access muss 'token' oder 'open' sein")
    s = store.get_setting("monitoring", {}) or {}
    s["access"] = access
    store.set_setting("monitoring", s)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    """Neues Token erzeugen; gespeichert wird nur der Hash. Das Token selbst wird nur einmal angezeigt."""
    token = secrets.token_urlsafe(32)
    s = store.get_setting("monitoring", {}) or {}
    s.update(token_hash=_hash(token), token_hint=token[-4:])
    store.set_setting("monitoring", s)
    return token


def delete_token():
    s = store.get_setting("monitoring", {}) or {}
    s.pop("token_hash", None)
    s.pop("token_hint", None)
    store.set_setting("monitoring", s)


def token_ok(token: str) -> bool:
    """Token gegen Umgebungsvariable und gespeicherten Hash prüfen, zeitkonstant."""
    token = (token or "").strip()
    if not token:
        return False
    env = os.environ.get(ENV_TOKEN, "").strip()
    if env and hmac.compare_digest(token.encode(), env.encode()):
        return True
    h = settings()["token_hash"]
    return bool(h) and hmac.compare_digest(_hash(token), h)


def bearer(auth_header: str) -> str:
    """Token aus „Authorization: Bearer …“, leer bei anderen Verfahren."""
    scheme, _, value = (auth_header or "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


# ---------- Bewertung ----------
def _conn_status(c: dict) -> tuple[str, str]:
    st = c.get("state")
    if st == "fehler":
        return "fail", "Verbindungs- oder Lesefehler"
    if c.get("vars_err"):
        return "degraded", "Variablen mit Fehler"
    if st == "verbunden" and c.get("error"):
        return "degraded", "Hinweis"
    return "ok", ""


def _target_status(t: dict) -> tuple[str, str]:
    """Zustand einer Datenbank mit kurzem Grund."""
    if t.get("ok") is False:
        return "fail", "Schreibfehler"
    if (t.get("buffer_pct") or 0) >= BUFFER_WARN_PCT:
        return "degraded", f"Puffer ≥ {BUFFER_WARN_PCT} %"
    return "ok", ""


def evaluate(conns: list[dict], tgts: list[dict], system: dict) -> dict:
    """conns = manager.diagnostics(), tgts = targets.diagnostics(), system = diag.system_info()."""
    comps = []
    for c in conns:
        if not c.get("running"):
            continue
        s, why = _conn_status(c)
        comps.append({"kind": "connection", "id": c["id"], "name": c["name"], "type": c["type"], "status": s, "reason": why})
    for t in tgts:
        if not t.get("enabled"):
            continue
        s, why = _target_status(t)
        comps.append({"kind": "target", "id": t["id"], "name": t["name"], "type": t["type"], "status": s, "reason": why})
    reasons = []
    cs = [x["status"] for x in comps if x["kind"] == "connection"]
    ts = [x["status"] for x in comps if x["kind"] == "target"]
    overall = "ok"
    if any(x != "ok" for x in cs + ts):
        overall = "degraded"
    free = system.get("disk_free_mb")
    if free is not None and free < DISK_WARN_MB:
        overall = "degraded" if overall == "ok" else overall
        reasons.append(f"Weniger als {DISK_WARN_MB} MB frei")
    if ts and all(x == "fail" for x in ts):
        overall = "fail"
        reasons.append("Keine Datenbank erreichbar")
    if cs and all(x == "fail" for x in cs):
        overall = "fail"
        reasons.append("Keine Verbindung liest")
    return {"status": overall, "reasons": reasons, "components": comps}


# ---------- Prometheus ----------
def _esc(v) -> str:
    return str(v).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _num(v) -> str:
    """Zahl im Prometheus-Format; Bool als 1 oder 0."""
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, int):
        return str(v)
    return repr(float(v))


class _Out:
    """Sammelt Metrik-Zeilen im Prometheus-Textformat."""

    def __init__(self):
        self.lines = []
        self.seen = set()

    def add(self, name, mtype, help_, value, labels=None):
        """Einen Wert anfügen. HELP und TYPE stehen je Metrik nur einmal, vor dem ersten Wert; None wird
        ausgelassen."""
        if value is None:
            return
        if name not in self.seen:
            self.seen.add(name)
            self.lines += [f"# HELP {name} {help_}", f"# TYPE {name} {mtype}"]
        lab = ",".join(f'{k}="{_esc(v)}"' for k, v in (labels or {}).items())
        self.lines.append(f"{name}{{{lab}}} {_num(value)}" if lab else f"{name} {_num(value)}")


def metrics(version: str, conns: list[dict], tgts: list[dict], system: dict) -> str:
    """Antwort für /metrics im Prometheus-Textformat."""
    h = evaluate(conns, tgts, system)
    o = _Out()
    P = "datacollector_"
    o.add(P + "info", "gauge", "Version des Datencollectors", 1, {"version": version, "runtime": system.get("runtime", "")})
    o.add(P + "uptime_seconds", "gauge", "Laufzeit seit dem Start", system.get("uptime_s"))
    o.add(P + "health_status", "gauge", "Gesamtzustand: 0 = ok, 1 = degraded, 2 = fail", LEVEL[h["status"]])
    o.add(P + "threads", "gauge", "Anzahl Threads", system.get("threads"))
    if system.get("disk_free_mb") is not None:
        o.add(P + "disk_free_bytes", "gauge", "Freier Speicher im Datenordner", system["disk_free_mb"] * 1048576)
        o.add(P + "disk_total_bytes", "gauge", "Größe des Datenträgers mit dem Datenordner", system["disk_total_mb"] * 1048576)

    status = {(x["kind"], x["id"]): x["status"] for x in h["components"]}
    for c in conns:
        lb = {"id": c["id"], "name": c["name"], "type": c["type"]}
        o.add(P + "connection_running", "gauge", "Verbindung ist gestartet (1) oder gestoppt (0)", bool(c.get("running")), lb)
        if not c.get("running"):
            continue
        st = status.get(("connection", c["id"]), "ok")
        o.add(P + "connection_up", "gauge", "Verbindung liest ohne Verbindungsfehler", st != "fail", lb)
        o.add(P + "connection_status", "gauge", "Zustand: 0 = ok, 1 = degraded, 2 = fail", LEVEL[st], lb)
        for stat, key in (("last", "read_ms"), ("avg", "read_ms_avg"), ("max", "read_ms_max")):
            if c.get(key) is not None:
                o.add(P + "connection_read_duration_seconds", "gauge",
                      "Lesedauer eines Zyklus (letzte, Durchschnitt und Maximum der letzten 60)", c[key] / 1000, {**lb, "stat": stat})
        o.add(P + "connection_interval_seconds", "gauge", "Eingestelltes Leseintervall", c.get("interval_s"), lb)
        o.add(P + "connection_cycles_total", "counter", "Lesezyklen seit dem Start der Verbindung", c.get("cycles") or 0, lb)
        o.add(P + "connection_reconnects_total", "counter", "Neuverbindungen seit dem Programmstart", c.get("reconnects") or 0, lb)
        o.add(P + "connection_last_read_timestamp_seconds", "gauge", "Zeitpunkt des letzten Lesezyklus (Unix-Zeit)", c.get("last_read"), lb)
        o.add(P + "connection_variables", "gauge", "Aktive Variablen", c.get("vars") or 0, lb)
        o.add(P + "connection_variables_error", "gauge", "Variablen mit Fehler im letzten Zyklus", c.get("vars_err") or 0, lb)

    for t in tgts:
        lb = {"id": t["id"], "name": t["name"], "type": t["type"]}
        o.add(P + "target_enabled", "gauge", "Datenbank ist aktiv (1) oder deaktiviert (0)", bool(t.get("enabled")), lb)
        if not t.get("enabled"):
            continue
        st = status.get(("target", t["id"]), "ok")
        o.add(P + "target_up", "gauge", "Letzter Schreibversuch erfolgreich (oder noch keiner)", st != "fail", lb)
        o.add(P + "target_status", "gauge", "Zustand: 0 = ok, 1 = degraded, 2 = fail", LEVEL[st], lb)
        o.add(P + "target_written_total", "counter", "Geschriebene Datensätze seit dem Start", t.get("written") or 0, lb)
        o.add(P + "target_dropped_total", "counter", "Verworfene Datensätze seit dem Start", t.get("dropped") or 0, lb)
        o.add(P + "target_buffered_records", "gauge", "Datensätze im Puffer (Speicher und Datei)", t.get("buffered") or 0, lb)
        o.add(P + "target_buffer_bytes", "gauge", "Belegter Pufferspeicher auf dem Datenträger", round((t.get("buffer_mb") or 0) * 1048576), lb)
        o.add(P + "target_buffer_limit_bytes", "gauge", "Größe, die der Puffer derzeit erreichen darf (Einstellung bzw. freier Speicherplatz)",
              round((t.get("buffer_limit_mb") or 0) * 1048576), lb)
        o.add(P + "target_buffer_ratio", "gauge", "Puffer-Füllstand (0 bis 1)", (t.get("buffer_pct") or 0) / 100, lb)
        o.add(P + "target_write_rate_per_minute", "gauge", "Geschriebene Datensätze pro Minute (Mittel 5 min)", t.get("rate_out_min") or 0, lb)
        o.add(P + "target_input_rate_per_minute", "gauge", "Eingehende Datensätze pro Minute (Mittel 5 min)", t.get("rate_in_min") or 0, lb)
        for stat, key in (("last", "write_ms"), ("avg", "write_ms_avg"), ("max", "write_ms_max")):
            if t.get(key) is not None:
                o.add(P + "target_write_duration_seconds", "gauge",
                      "Schreibdauer je Stapel (letzte, Durchschnitt und Maximum der letzten 60)", t[key] / 1000, {**lb, "stat": stat})
        o.add(P + "target_busy_ratio", "gauge", "Anteil der Zeit, in der geschrieben wird (0 bis 1, Mittel 5 min)", (t.get("busy_pct") or 0) / 100, lb)
        us = t.get("usage") or {}
        o.add(P + "target_size_bytes", "gauge", "Belegter Speicher der Datenbank", us.get("size_bytes"), lb)
        o.add(P + "target_size_limit_bytes", "gauge", "Höchstgröße der Datenbank, soweit bekannt", us.get("limit_bytes"), lb)
        o.add(P + "target_last_write_timestamp_seconds", "gauge", "Zeitpunkt des letzten erfolgreichen Schreibens (Unix-Zeit)", t.get("last_write"), lb)
    return "\n".join(o.lines) + "\n"
