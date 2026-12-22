"""Überwachung: liefert dem Monitor Störungen und aktuelle Werte und stellt die Liste offener Meldungen zusammen."""
from __future__ import annotations

import time

from .. import (alarms as alarms_mod, anomaly as anomaly_mod, backup, collector as collector_mod, diag, notify, remote_backup,
                retention, store, targets as targets_mod, usage)
from ..collector import manager
from ..targets import targets
from . import dbquery


def _monitor_states():
    """Alle überwachten Punkte als {Schlüssel: (Name, gestört?, Fehlertext)}.

    Der Buchstabe im Schlüssel sagt, was es ist: c Verbindung, t Datenbank, b Puffer, s Speicherplatz einer
    Datenbank, r Verdichtung. Dazu disk, backup und backup_remote."""
    out = {}
    names = {c["id"]: c["name"] for c in store.list_connections()}
    db_warn = float(notify.get_cfg().get("db_warn_pct") or 0)
    for cid, st in manager.status().items():
        if st.get("running"):
            out[f"c{cid}"] = (f"Verbindung „{names.get(cid, cid)}“", st.get("state") == "fehler", st.get("error"))
    for tid, st in targets.status().items():
        if st.get("enabled"):
            out[f"t{tid}"] = (f"Datenbank „{st['name']}“", st.get("ok") is False, st.get("last_error"))
            warn = targets_mod.buffer_settings()["warn_pct"]
            pct = st.get("buffer_pct") or 0
            out[f"b{tid}"] = (f"Puffer für „{st['name']}“", pct >= warn,
                              f"zu {pct:.0f} % gefüllt ({st.get('buffer_mb', 0)} von {st.get('buffer_limit_mb', 0):.0f} MB). "
                              + ("Der freie Speicherplatz begrenzt den Puffer. " if st.get("buffer_disk_limited") else "") +
                              "Ist der Puffer voll, werden die ältesten Werte verworfen.")
            full = usage.full_state(st["name"], st.get("usage"), db_warn, f"s{tid}" in monitor.since)
            if full:
                out[f"s{tid}"] = full
    sp = targets_mod.buffer_space()
    free, reserve = sp["disk_free_mb"], sp["disk_reserve_mb"]
    out["disk"] = ("Speicherplatz im Datenordner", free is not None and free < 2 * reserve,
                   f"Nur noch {free} MB frei. Unter {reserve} MB nimmt der Puffer bei einem Datenbank-Ausfall "
                   "keine weiteren Werte auf die Festplatte.")
    err = backup.last_error()
    out["backup"] = ("Automatische Konfig-Sicherung", bool(err), err)
    rerr = remote_backup.last_error()
    out["backup_remote"] = ("Zusätzliches Sicherungsziel", bool(rerr), rerr)
    tnames = {t["id"]: t["name"] for t in store.list_targets()}
    rerrs = retention.last_errors()
    for tid, name in tnames.items():
        out[f"r{tid}"] = (f"Verdichtung für „{name}“", tid in rerrs, rerrs.get(tid))
    return out


def _monitor_values():
    """Aktuelle Werte für die Grenzwert-Alarme: (werte, vids laufender Verbindungen, anzeigenamen)."""
    values, running, names, unit_of = {}, set(), {}, {}
    status = manager.status()
    for c in store.list_connections():
        st = status.get(c["id"]) or {}
        for v in store.list_variables(c["id"]):
            names[v["id"]] = f"{v['name']} ({c['name']})"
            if dbquery.unit_of(v):
                unit_of[v["id"]] = dbquery.unit_of(v)
            if st.get("running") and v.get("enabled"):
                running.add(v["id"])
                e = (st.get("values") or {}).get(str(v["id"]))
                if e:
                    values[v["id"]] = e
    return values, running, names, unit_of


monitor = notify.Monitor(_monitor_states, _monitor_values)
collector_mod.VALUE_HOOKS.append(monitor.anomaly.observe)   # Schaltspiele exakt zählen


def alarm_feed() -> list[dict]:
    """Offene Meldungen für /api/v1/alarms (Android-App): Grenzwert-Alarme, Anomalien und Störungen."""
    names = {}
    for c in store.list_connections():
        for v in store.list_variables(c["id"]):
            names[v["id"]] = (c["name"], v["name"], dbquery.unit_of(v))
    out = []
    snap = monitor.alarm_snapshot()
    for r in alarms_mod.get_rules():
        s = snap.get(r["id"]) or {}
        if s.get("status") != "Alarm":
            continue
        cn, vn, unit = names.get(r["vid"], (None, None, ""))
        out.append({"key": f"limit:{r['id']}", "kind": "limit", "name": r["name"], "connection": cn, "variable": vn,
                    "value": s.get("value"), "unit": unit, "since": s.get("came"),
                    "detail": alarms_mod.describe(r, unit)})
    asnap = monitor.anomaly_snapshot()
    for r in anomaly_mod.get_rules():
        s = asnap.get(r["id"]) or {}
        if s.get("status") != "Alarm":
            continue
        cn, vn, unit = names.get(r["vid"], (None, None, ""))
        last = s.get("last") or {}
        out.append({"key": f"anomaly:{r['id']}", "kind": "anomaly", "name": r["name"], "connection": cn, "variable": vn,
                    "value": last.get("q"), "unit": unit, "since": s.get("came"), "detail": None})
    states = _monitor_states()
    for key, mins in (monitor.snapshot().get("disturbed") or {}).items():
        name, bad, err = states.get(key, (key, False, None))[:3]
        if not bad:
            continue
        out.append({"key": f"fault:{key}", "kind": "fault", "name": name, "connection": None, "variable": None,
                    "value": None, "unit": "", "since": time.time() - float(mins) * 60,
                    "detail": diag.redact(str(err))[:300] if err else None})
    return out
