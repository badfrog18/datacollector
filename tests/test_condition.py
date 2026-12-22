"""Bedingtes Aufzeichnen: Texte/Logik im Formel-Parser, Bedingung je Verbindung/Variable, Schreiben im Worker."""
import os
import tempfile
import time

import pytest

os.environ.setdefault("COLLECTOR_DB", os.path.join(tempfile.mkdtemp(), "collector.db"))

from app.web import guard  # noqa: E402
from app import condition, formula as fx  # noqa: E402


def calc(text, values):
    def lookup(n):
        if n not in values:
            raise fx.MissingValue(n)
        return values[n]
    return fx.evaluate(fx.compile_formula(text), lookup)


S = {"status": "printing", "P": 12.0, "aus": 0.0}


@pytest.mark.parametrize("text,exp", [
    ('status == "printing"', 1), ("status == 'printing'", 1), ('status != "printing"', 0),
    ('status == "idle"', 0), ('"a" == "a"', 1), ('P == "12"', 0),
    ('or(status == "paused", status == "printing")', 1), ('and(P > 10, status == "printing")', 1),
    ("and(P > 10, aus)", 0), ("not(aus)", 1), ("not(P)", 0),
    ("or(1, Fehlt)", 1), ("and(0, Fehlt)", 0),     # wertet nur so weit aus wie nötig
    ('if(status == "printing", P, 0)', 12),
])
def test_text_und_logik(text, exp):
    assert calc(text, S) == exp


@pytest.mark.parametrize("text", ['status + 1', 'status > "a"', 'not(status)', 'abs(status)', 'if(status, 1, 0)'])
def test_rechnen_mit_text_ist_fehler(text):
    with pytest.raises(ValueError):
        calc(text, S)


def test_text_zu_lang():
    with pytest.raises(fx.FormulaError):
        fx.compile_formula('"' + "x" * 201 + '"')


def test_validate_ohne_zeitfunktionen():
    condition.validate('status == "printing"')
    condition.validate("")
    with pytest.raises(fx.FormulaError):
        condition.validate("integral(P) > 1")


def test_condition_of_variable_ersetzt_verbindung():
    conn = {"write": {"condition": 'status == "printing"'}}
    assert condition.condition_of(conn, {}) == 'status == "printing"'
    assert condition.condition_of(conn, {"write": {"condition": " 1 "}}) == "1"
    assert condition.condition_of({}, {"write": {"mode": "immer"}}) == ""


class _W:
    def __init__(self, conn, values):
        self.conn, self.values = conn, values


def test_evaluator_eigene_und_fremde_werte(monkeypatch):
    from app import store
    for c in store.list_connections():
        store.delete_connection(c["id"])
    k2 = store.create_connection({"name": "K2", "type": "simulator", "params": {}})
    pv = store.create_connection({"name": "PV", "type": "simulator", "params": {}, "interval_s": 10})
    vs = store.create_variable(k2, {"name": "status", "params": {}})
    vt = store.create_variable(k2, {"name": "temp", "params": {}})
    vp = store.create_variable(pv, {"name": "PAC", "params": {}})
    store.create_variable(pv, {"name": "temp", "params": {}})
    now = time.time()
    own_vars = store.list_variables(k2)
    own_vals = {vs: {"value": "printing", "ts": now}, vt: {"value": 200.0, "ts": now}}
    workers = {pv: _W({"interval_s": 10}, {vp: {"value": "1500,5", "ts": now - 30}})}
    ev = condition.Evaluator()

    def chk(text, vals=own_vals, wk=workers, t=now):
        return ev.check(text, k2, own_vars, vals, wk, t)
    assert chk('status == "printing"') == (True, None)
    assert chk('status == "idle"') == (False, "Bedingung nicht erfüllt")
    assert chk("[PV/PAC] > 1000")[0] and chk("PAC > 1000")[0]   # Text mit Komma als Zahl
    assert chk("temp > 100")[0]                                  # eigene Verbindung zuerst
    ok, why = chk("[PV/temp] > 0")
    assert not ok and "Kein Wert" in why
    ok, why = chk("PAC > 1000", t=now + 100)                     # 3 × 10 s + 30 s überschritten
    assert not ok and "veraltet" in why
    # eigenes Abfrageintervall der Quelle (300 s) zählt: 3 × 300 s + 30 s
    store.update_variable(vp, {"interval_s": 300})
    ev2 = condition.Evaluator()
    assert ev2.check("PAC > 1000", k2, own_vars, own_vals, workers, now + 600)[0]
    assert not ev2.check("PAC > 1000", k2, own_vars, own_vals, workers, now + 1000)[0]
    ok, why = chk("Gibtsnicht > 0")
    assert not ok and "Unbekannte Variable" in why
    ok, why = chk("status ==")
    assert not ok and why.startswith("Bedingung:")
    ok, why = chk('status == "printing"', vals={vs: {"value": None, "error": "weg", "ts": now}})
    assert not ok


class _Plugin:
    def __init__(self):
        self.vals = {}

    def read(self, variables):
        return {v["id"]: self.vals[v["name"]] for v in variables if v["name"] in self.vals}


def test_worker_schreibt_nur_bei_erfuellter_bedingung(monkeypatch):
    from app import collector, store
    for c in store.list_connections():
        store.delete_connection(c["id"])
    cid = store.create_connection({"name": "K2", "type": "simulator", "params": {},
                                   "write": {"mode": "aenderung", "condition": 'status == "printing"'}})
    store.create_variable(cid, {"name": "status", "params": {}, "write": {"condition": "1"}})
    vt = store.create_variable(cid, {"name": "temp", "params": {}})
    sent = []
    monkeypatch.setattr(collector.targets, "dispatch", lambda ids, recs: sent.extend(recs))
    w = collector.Worker(store.get_connection(cid))
    w.plugin = _Plugin()

    def cycle(status, temp):
        sent.clear()
        w.plugin.vals = {"status": status, "temp": temp}
        w.due.clear()   # jeder Aufruf ist ein fälliger Zyklus
        w._cycle()
        return {k for r in sent for k in r["fields"]}
    assert cycle("idle", 25.0) == {"status"}                 # status hat eigene Bedingung „1“ = immer
    assert w.values[vt]["skipped"] == "Bedingung nicht erfüllt" and w.values[vt]["value"] == 25.0
    assert cycle("printing", 25.0) == {"status", "temp"}     # temp erstmals
    assert cycle("printing", 25.0) == set()                  # nur bei Änderung
    assert cycle("idle", 25.0) == {"status"}
    assert cycle("printing", 25.0) == {"status", "temp"}     # nach der Pause sofort wieder schreiben


def test_api_prueft_bedingung(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main, store
    from app.plugins import load_plugins
    load_plugins()
    for c in store.list_connections():
        store.delete_connection(c["id"])
    monkeypatch.setattr(main.manager, "restart_if_running", lambda cid: None)
    monkeypatch.setattr(main.manager, "start", lambda cid: None)
    monkeypatch.setattr(main.manager, "stop", lambda cid: None)
    monkeypatch.setattr(guard, "current_user", lambda request: {"id": 1, "username": "t", "role": "admin"})
    monkeypatch.setattr(main.auth, "audit", lambda *a, **k: None)
    cl = TestClient(main.app, headers={"X-DC": "1"})
    r = cl.post("/api/connections", json={"name": "A", "type": "simulator", "write": {"condition": "1 +"}})
    assert r.status_code == 400 and "Bedingung" in r.text
    r = cl.post("/api/connections", json={"name": "A", "type": "simulator", "write": {"condition": 'x == "y"'}})
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    r = cl.post(f"/api/connections/{cid}/variables", json={"name": "v", "params": {}, "write": {"condition": ["x"]}})
    assert r.status_code == 400
    r = cl.post(f"/api/connections/{cid}/variables", json={"name": "v", "params": {}, "write": {"condition": "v > 1"}})
    assert r.status_code == 200
    vid = r.json()["id"]
    r = cl.post(f"/api/connections/{cid}/variables/bulk-update",
                json={"ids": [vid], "set": {"write_patch": {"condition": "(("}}})
    assert r.status_code == 400
    r = cl.post("/api/connections/bulk-update", json={"ids": [cid], "set": {"write_patch": {"condition": "(("}}})
    assert r.status_code == 400
    # CSV: Spalte bedingung exportieren; Import ohne Spalte lässt die Bedingung stehen
    csv = cl.get(f"/api/connections/{cid}/variables.csv").text
    assert "bedingung" in csv.splitlines()[0] and "v > 1" in csv
    cl.post(f"/api/connections/{cid}/variables.csv", content="name;schreiben\nv;immer\n")
    assert store.get_variable(vid)["write"] == {"mode": "immer", "condition": "v > 1"}
    cl.post(f"/api/connections/{cid}/variables.csv", content="name;bedingung\nv;\n")
    assert "condition" not in store.get_variable(vid)["write"]
