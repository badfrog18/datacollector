"""MCP-Server /mcp (app/mcp_server.py): Rechte, Werkzeuge, Limits."""
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.web import common, variables  # noqa: E402
from app import apitokens, auth, store  # noqa: E402

H = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main, mcp_server
    from app.plugins import load_plugins
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    auth._FAILS.clear()
    mcp_server.RATE.hits.clear()
    load_plugins()
    store.db()
    admin = auth.create_user({"username": "admin", "pw_hash": auth.hash_pw("geheim123"), "role": "admin"})
    editor = auth.create_user({"username": "bea", "pw_hash": auth.hash_pw("geheim123"), "role": "bearbeiter"})
    viewer = auth.create_user({"username": "bet", "pw_hash": auth.hash_pw("geheim123"), "role": "betrachter"})
    cid = store.create_connection({"name": "SPS", "type": "http_json", "enabled": False, "interval_s": 1,
                                   "measurement": "", "tags": {},
                                   "params": {"base_url": "http://10.0.0.5/data", "auth": "Basic", "password": "streng-geheim"}})
    v1 = store.create_variable(cid, {"name": "Leistung", "params": {"json_path": "p"}, "unit": "W"})
    store.create_variable(cid, {"name": "Zähler", "params": {"json_path": "e"}, "unit": "kWh"})
    now = time.time()
    monkeypatch.setattr(main.manager, "status", lambda: {cid: {
        "running": True, "state": "verbunden", "error": None, "last_read": now,
        "values": {str(v1): {"value": 1234.5, "error": None, "ts": now}}}})
    monkeypatch.setattr(main.manager, "restart_if_running", lambda cid: None)
    monkeypatch.setattr(main.manager, "start", lambda cid: None)
    monkeypatch.setattr(main.manager, "stop", lambda cid: None)
    tok = {name: apitokens.create(uid, name, scope, 30)[0] for name, uid, scope in (
        ("ar", admin, "read"), ("aw", admin, "write"), ("er", editor, "read"), ("ew", editor, "write"),
        ("vw", viewer, "write"))}
    yield TestClient(main.app), main, tok, cid
    if store._db is not None:
        store._db.close()
    store._db = None


def rpc(client, token, method, params=None, headers=None):
    h = {**H, **(headers or {})}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return client.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})


def call(client, token, tool, **args):
    r = rpc(client, token, "tools/call", {"name": tool, "arguments": args})
    assert r.status_code == 200, r.text
    res = r.json()["result"]
    text = res["content"][0]["text"]
    if res.get("isError"):
        return None, text
    return json.loads(text), None


def tool_names(client, token):
    r = rpc(client, token, "tools/list")
    assert r.status_code == 200, r.text
    return {t["name"] for t in r.json()["result"]["tools"]}


def test_auth_and_roles(env):
    c, main, tok, cid = env
    assert rpc(c, None, "tools/list").status_code == 401
    assert rpc(c, "dct_falsch" + "x" * 40, "tools/list").status_code == 401
    assert rpc(c, tok["vw"], "tools/list").status_code == 403           # Betrachter: kein Zugriff
    r = rpc(c, tok["ar"], "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                         "clientInfo": {"name": "t", "version": "1"}})
    assert r.status_code == 200 and r.json()["result"]["serverInfo"]["name"] == "datencollector"
    # fremde Webseite (Origin) darf nicht
    assert rpc(c, tok["ar"], "tools/list", headers={"Origin": "http://evil.example"}).status_code == 403


def test_write_tools_hidden_for_read_token(env):
    c, main, tok, cid = env
    from app import mcp_server
    read = tool_names(c, tok["ar"])
    assert "get_history" in read and not (read & mcp_server.WRITE_TOOLS)
    assert mcp_server.WRITE_TOOLS <= tool_names(c, tok["aw"])
    assert tool_names(c, tok["ew"]) == tool_names(c, tok["aw"]) - mcp_server.ADMIN_TOOLS
    assert not any("delete" in n for n in tool_names(c, tok["aw"]))
    data, err = call(c, tok["ar"], "create_connection", name="X", type="simulator")
    assert data is None and "write access" in err
    assert not any(x["name"] == "X" for x in store.list_connections())


def test_read_tools(env):
    c, main, tok, cid = env
    d, _ = call(c, tok["er"], "list_connections")
    assert d[0]["name"] == "SPS" and d[0]["variables"] == 2 and d[0]["state"] == "verbunden"
    d, _ = call(c, tok["er"], "get_connection", connection="SPS")
    assert d["params"]["password"] == "********" and "streng-geheim" not in json.dumps(d)
    d, _ = call(c, tok["er"], "list_variables", search="zäh")
    assert [v["name"] for v in d["items"]] == ["Zähler"] and d["items"][0]["unit"] == "kWh"
    d, _ = call(c, tok["er"], "get_current_values", connection="SPS")
    assert d["items"][0]["value"] == 1234.5 and d["items"][0]["unit"] == "W"
    d, _ = call(c, tok["er"], "list_connection_types", type="http_json")
    assert any(f["key"] == "base_url" for f in d["connection_params"])
    d, err = call(c, tok["er"], "get_connection", connection="Gibtsnicht")
    assert d is None and "not found" in err
    d, _ = call(c, tok["er"], "get_diagnostics", log_lines=5)
    assert "system" in d and d["connections"][0]["name"] == "SPS"
    d, _ = call(c, tok["er"], "get_alarms")
    assert d == []


def test_get_log(env):
    c, main, tok, cid = env
    from app import eventlog
    eventlog.LOG.start("1")
    try:
        eventlog.LOG.problem("verbindung", cid, "SPS", "Adresse falsch", level="warn", vid=1, variable="Leistung")
        d, _ = call(c, tok["er"], "get_log", connection="SPS", active_only=True)
        e, = d["entries"]
        assert d["total"] == 1 and e["variable"] == "Leistung" and e["level"] == "warning" and e["end"] is None
        d, err = call(c, tok["er"], "get_log", kind="quatsch")
        assert d is None and "Invalid kind" in err
    finally:
        eventlog.LOG.stop()


def test_history_and_limits(env, monkeypatch):
    c, main, tok, cid = env
    from app import api_v1, mcp_server
    store.create_target({"name": "Influx", "type": "influxdb", "enabled": True, "params": {}})

    async def fake_hist(tid, conn, meas, fields, s, e, points, agg="mean"):
        assert agg == "stats"
        # Mittel i, echte Spitzen i-5 / i+100 (zeigt, dass min/max nicht aus den Mittelwerten kommen)
        return {f: [[int((s + i * 60) * 1000), float(i), i - 5.0, i + 100.0, 2] for i in range(points)] for f in fields}, 60
    monkeypatch.setitem(api_v1._ctx, "history", fake_hist)
    d, _ = call(c, tok["ar"], "get_history", connection="SPS", variables=["Leistung"], points=50)
    s = d["series"]["Leistung"]
    assert s["unit"] == "W" and len(s["points"]) == 50 and s["stats"]["max"] == 149 and s["stats"]["min"] == -5
    assert s["stats"]["n"] == 100 and s["stats"]["mean"] == 24.5 and s["stats"]["first"] == 0 and s["stats"]["last"] == 49
    assert s["stats"]["max_time"] == s["points"][-1][0]
    assert s["points"][0][0].endswith("Z") and len(s["points"][0]) == 2
    d, _ = call(c, tok["ar"], "get_history", connection="SPS", variables=["Leistung"], points=50, min_max=True)
    assert d["series"]["Leistung"]["points"][3][1:] == [3.0, -2.0, 103.0]
    d, _ = call(c, tok["ar"], "get_history", connection="SPS", variables=["Leistung"], summary_only=True)
    assert "points" not in d["series"]["Leistung"]
    d, err = call(c, tok["ar"], "get_history", connection="SPS", variables=["Leistung"], points=5000)
    assert d is None                                         # über dem Limit von 1000
    monkeypatch.setattr(mcp_server, "MAX_CHARS", 500)
    d, err = call(c, tok["ar"], "get_history", connection="SPS", variables=["Leistung"], points=200)
    assert d is None and "too large" in err


def test_configure(env):
    c, main, tok, cid = env
    d, err = call(c, tok["ew"], "create_connection", name="Sim", type="simulator", interval_s=2)
    assert err is None and d["enabled"] is False
    new = next(x for x in store.list_connections() if x["name"] == "Sim")
    assert new["interval_s"] == 2
    d, err = call(c, tok["ew"], "create_connection", name="Sim", type="simulator")
    assert "already exists" in err
    d, err = call(c, tok["ew"], "create_connection", name="Kaputt", type="gibtsnicht")
    assert d is None and "Unbekannter Verbindungstyp" in err
    # SQL als Quelle nur Admin
    sql = next((k for k, cls in main.REGISTRY.items() if common._is_sql_source(k)), None)
    if sql:
        d, err = call(c, tok["ew"], "create_connection", name="Q", type=sql, params={"host": "x"})
        assert d is None and "Admin" in err
    # Ändern: Passwort bleibt, Adresswechsel ohne neues Passwort abgelehnt
    d, err = call(c, tok["ew"], "update_connection", connection="SPS", interval_s=10)
    assert err is None
    sps = store.get_connection(cid)
    assert sps["interval_s"] == 10 and sps["params"]["password"] == "streng-geheim"
    d, err = call(c, tok["ew"], "update_connection", connection="SPS", params={"base_url": "http://evil.example/"})
    assert d is None and "Passwort" in err
    assert store.get_connection(cid)["params"]["base_url"] == "http://10.0.0.5/data"
    # Variablen anlegen
    d, err = call(c, tok["ew"], "add_variables", connection="Sim", variables=[
        {"name": "Sinus", "params": {}, "unit": "W"}, {"name": "Zähler", "params": {}, "unit": "kWh", "meter": "strom_bezug"}])
    assert err is None and d["created"] == ["Sinus", "Zähler"]
    vs = {v["name"]: v for v in store.list_variables(new["id"])}
    assert vs["Zähler"]["meter"]["kind"] == "strom_bezug" and vs["Zähler"]["unit"] == "kWh"
    d, _ = call(c, tok["ew"], "add_variables", connection="Sim", variables=[{"name": "Sinus"}])
    assert d["created"] == [] and d["skipped"][0]["reason"] == "exists"
    # Änderungsprotokoll mit Token-Name
    rows = store.db().execute("SELECT username, action FROM audit ORDER BY id").fetchall()
    assert any("Token „ew“" in r[0] and r[1] == "MCP: Verbindung angelegt" for r in rows)
    assert any(r[1] == "MCP: Variablen angelegt" for r in rows)
    assert not any(r[1] == "Änderung" for r in rows)


def test_test_connection_redacts(env, monkeypatch):
    c, main, tok, cid = env
    from app import diag
    monkeypatch.setattr(diag, "run_test", lambda conn, vs, running=False: {
        "ok": False, "values": {}, "info": {},
        "steps": [{"id": "handshake", "status": "fail", "detail": "http://u:pw@host/?password=abc failed"}]})
    d, err = call(c, tok["aw"], "test_connection", connection="SPS")
    assert err is None and "abc" not in json.dumps(d) and ":pw@" not in json.dumps(d)


def test_rate_limit(env, monkeypatch):
    c, main, tok, cid = env
    from app import mcp_server
    monkeypatch.setattr(mcp_server.RATE, "per_min", 3)
    codes = [rpc(c, tok["ar"], "tools/list").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert rpc(c, tok["er"], "tools/list").status_code == 200       # anderer Token, eigenes Kontingent



def test_get_connection_masks_header_values(tmp_path, monkeypatch):
    """„Zusätzliche Header“ einer HTTP-Verbindung tragen oft API-Schlüssel: Namen ja, Werte nie."""
    from app import mcp_server, store
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    store.db()
    try:
        store.create_connection({"name": "API", "type": "http_json", "enabled": False, "interval_s": 5, "measurement": "",
                                 "tags": {}, "params": {"url": "http://127.0.0.1/x", "headers": "X-Api-Key: geheim\nAccept: a/b"}})
        c = mcp_server._ctx["mask"](store.list_connections()[0])
        assert "geheim" not in c["params"]["headers"]        # auch die Oberfläche bekommt nur die Namen
        assert c["params"]["headers"] == "X-Api-Key: ********\nAccept: ********"
        tok = mcp_server._user_var.set({"username": "a", "role": "admin"})
        try:
            import asyncio
            import json
            tool = next(t for t in asyncio.run(mcp_server.mcp.list_tools()) if t.name == "get_connection")
            out = asyncio.run(mcp_server.mcp.call_tool("get_connection", {"connection": "API"}))
        finally:
            mcp_server._user_var.reset(tok)
        text = json.dumps(out, default=str, ensure_ascii=False)
        assert tool and "geheim" not in text and "X-Api-Key: ********" in text
    finally:
        store._db.close()
        store._db = None


def test_add_variables_checks_addresses(env, monkeypatch):
    from app import mcp_server
    c, main, tok, cid = env
    seen = []

    def fake_check(conn, params_list):
        seen.append(conn["name"])
        return {i: "Unbekannte Adresse" for i, p in enumerate(params_list) if p.get("json_path") == "falsch"}
    monkeypatch.setitem(mcp_server._ctx, "check_variables", fake_check)
    d, err = call(c, tok["ew"], "add_variables", connection="SPS", variables=[
        {"name": "Gut", "params": {"json_path": "g"}}, {"name": "Schlecht", "params": {"json_path": "falsch"}}])
    assert err is None and d["created"] == ["Gut"]
    assert d["skipped"] == [{"name": "Schlecht", "reason": "Unbekannte Adresse"}] and seen == ["SPS"]
    # Ohne Prüfung wird angelegt
    d, _ = call(c, tok["ew"], "add_variables", connection="SPS", check_addresses=False,
                variables=[{"name": "Schlecht", "params": {"json_path": "falsch"}}])
    assert d["created"] == ["Schlecht"]

    # Gerät nicht erreichbar: anlegen, aber warnen
    def offline(conn, params_list):
        raise ConnectionError("timeout")
    monkeypatch.setitem(mcp_server._ctx, "check_variables", offline)
    d, _ = call(c, tok["ew"], "add_variables", connection="SPS", variables=[{"name": "Neu", "params": {"json_path": "n"}}])
    assert d["created"] == ["Neu"] and "not reachable" in d["warnings"][0]


def test_update_variables(env, monkeypatch):
    from app import mcp_server
    c, main, tok, cid = env
    monkeypatch.setitem(mcp_server._ctx, "check_variables", lambda conn, pl: {})
    assert "update_variables" not in tool_names(c, tok["er"])
    d, err = call(c, tok["ew"], "update_variables", connection="SPS", changes=[
        {"variable": "Leistung", "enabled": False, "unit": "kW", "params": {"json_path": "p2"}},
        {"variable": "Zähler", "name": "Leistung"},
        {"variable": "Gibtsnicht", "enabled": False},
        {"variable": "Zähler"}])
    assert err is None
    assert d["changed"] == [{"variable": "Leistung", "changed": ["enabled", "params", "unit"]}]
    reasons = [(s["variable"], s["reason"]) for s in d["skipped"]]
    assert "already exists" in reasons[0][1] and reasons[1] == ("Gibtsnicht", "not found")
    assert reasons[2] == ("Zähler", "nothing to change")
    v = next(x for x in store.list_variables(cid) if x["name"] == "Leistung")
    assert v["enabled"] is False and v["unit"] == "kW" and v["params"] == {"json_path": "p2"}
    d, err = call(c, tok["ew"], "update_variables", connection="SPS", changes=[{"variable": "Leistung", "scale": "nan"}])
    assert d is None and err
    d, _ = call(c, tok["ew"], "update_variables", connection="SPS", changes=[{"variable": str(v["id"]), "name": "P"}])
    assert d["changed"][0]["changed"] == ["name"]
    assert {x["name"] for x in store.list_variables(cid)} == {"P", "Zähler"}
    rows = store.db().execute("SELECT action FROM audit").fetchall()
    assert any(r[0] == "MCP: Variablen geändert" for r in rows)


def test_variable_meter_and_other_fields(env, monkeypatch):
    """Alle Felder des Variablen-Dialogs sind auch über MCP einstellbar."""
    from app import mcp_server
    c, main, tok, cid = env
    monkeypatch.setitem(mcp_server._ctx, "check_variables", lambda conn, pl: {})

    def change(**kw):
        d, err = call(c, tok["ew"], "update_variables", connection="SPS", changes=[{"variable": "Zähler", **kw}])
        assert err is None, err
        return d

    def var(name="Zähler"):
        return next(x for x in store.list_variables(cid) if x["name"] == name)

    # Zählerart setzen: Einheit der Variable gilt auch für den Zähler, Rest sind Vorgabewerte
    assert change(meter="strom_bezug")["changed"] == [{"variable": "Zähler", "changed": ["meter"]}]
    assert var()["meter"] == {"kind": "strom_bezug", "unit": "kWh", "rollover": 0, "max_per_h": 0,
                              "ignore_zero": True, "stichtag": "01-01"}
    # Optionen einzeln ändern, null = Vorgabewert, Art und übrige Optionen bleiben
    change(meter_options={"rollover": 65536, "stichtag": "10-01"})
    change(meter_options={"rollover": None, "ignore_zero": False}, unit="MWh")
    m = var()["meter"]
    assert (m["kind"], m["unit"], m["rollover"], m["ignore_zero"], m["stichtag"]) == ("strom_bezug", "MWh", 0, False, "10-01")
    change(meter="waerme")
    assert var()["meter"]["kind"] == "waerme" and var()["meter"]["stichtag"] == "10-01"
    # Tags, Schreibregel: nur angegebene Schlüssel, null entfernt
    change(tags={"ort": "Keller", "art": "x"}, measurement="energie", interval_s=60,
           write={"mode": "aenderung", "deadband": 0.5, "condition": "Leistung > 5"})
    change(tags={"art": None}, write={"deadband": None})
    v = var()
    assert v["tags"] == {"ort": "Keller"} and v["measurement"] == "energie"
    assert v["write"] == {"mode": "aenderung", "condition": "Leistung > 5"}
    d, _ = call(c, tok["er"], "list_variables", connection="SPS", search="Zähler")
    e = d["items"][0]
    assert e["meter"] == "waerme" and e["meter_options"] == {"ignore_zero": False, "stichtag": "10-01"}
    assert e["write"] == v["write"] and e["tags"] == v["tags"] and e["interval_s"] == 60 and e["measurement"] == "energie"
    # Kein Zähler mehr: Einheit der Variable bleibt; Optionen ohne Art werden abgelehnt
    change(meter="")
    assert not var()["meter"] and var()["unit"] == "MWh"
    assert "meter kind" in change(meter_options={"rollover": 5})["skipped"][0]["reason"]
    # Ungültiges ändert nichts
    assert "Bedingung" in change(write={"condition": "Leistung >"})["skipped"][0]["reason"]
    for bad in ({"meter": "strom"}, {"meter_options": {"stichtag": "13-01"}}, {"write": {"mode": "x"}}, {"write": {"modus": "immer"}}):
        d, err = call(c, tok["ew"], "update_variables", connection="SPS", changes=[{"variable": "Zähler", **bad}])
        assert d is None and err
    assert var()["write"] == v["write"] and not var()["meter"]
    # Anlegen mit denselben Feldern, Einheit bis 16 Zeichen wie in der Oberfläche
    d, err = call(c, tok["ew"], "add_variables", connection="SPS", variables=[
        {"name": "Gas", "params": {"json_path": "g"}, "unit": "m³ (Normkubik)", "meter": "gas", "meter_options": {"max_per_h": 10},
         "interval_s": 300, "measurement": "gas", "tags": {"a": "b"}, "write": {"mode": "immer"}},
        {"name": "Falsch", "params": {"json_path": "f"}, "meter_options": {"max_per_h": 10}},
        {"name": "Falsch2", "params": {"json_path": "f"}, "write": {"condition": "("}}])
    assert err is None and d["created"] == ["Gas"] and len(d["skipped"]) == 2
    g = var("Gas")
    assert g["meter"]["kind"] == "gas" and g["meter"]["max_per_h"] == 10 and g["meter"]["unit"] == g["unit"] == "m³ (Normkubik)"
    assert (g["interval_s"], g["measurement"], g["tags"], g["write"]) == (300, "gas", {"a": "b"}, {"mode": "immer"})


def test_dashboards(env):
    c, main, tok, cid = env
    assert "save_dashboard" not in tool_names(c, tok["er"]) and "list_dashboards" in tool_names(c, tok["er"])
    d, err = call(c, tok["ew"], "save_dashboard", name="Heizung", tiles=[
        {"c": "SPS", "f": "Leistung", "kind": "gauge", "min": 0, "max": 10}])
    assert err is None and d["tiles"] == 1
    did = d["id"]
    d, err = call(c, tok["ew"], "save_dashboard", name="X", tiles=[{"c": "SPS", "f": "Gibtsnicht"}])
    assert d is None and "nicht gefunden" in err
    d, err = call(c, tok["ew"], "save_dashboard", name="Y", id="deadbeef", tiles=[])
    assert d is None and "not found" in err
    d, err = call(c, tok["ew"], "save_dashboard", id=did, name="Heizung neu", shared=False, tiles=[
        {"c": "SPS", "f": "Leistung"}, {"c": "SPS", "f": "Zähler", "kind": "value", "dec": 1}])
    assert err is None and d["id"] == did and d["tiles"] == 2
    d, _ = call(c, tok["er"], "list_dashboards")
    assert [x["name"] for x in d["items"]] == ["Heizung neu"] and len(d["items"][0]["tiles"]) == 2


def test_dashboards_new_tile_kinds(env):
    """Alle Kacheltypen über MCP anlegen, unverändert wieder lesen und über die API mit Token abrufen."""
    from app import dash_images, dashboard
    c, main, tok, cid = env
    img = dash_images.save(b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 10"/>')["id"]
    v = {"c": "SPS", "f": "Leistung"}
    tiles = [{"kind": k, **v} for k in dashboard.SINGLE] + [
        {"kind": "bars", **v, "period": "monat", "count": 6, "compare": True},
        {"kind": "multi", "items": [v, {"c": "SPS", "f": "Zähler", "label": "Z"}], "range_s": 86400},
        {"kind": "timeline", "items": [v], "range_s": 259200, "thr": 100},
        {"kind": "flow", "items": [{**v, "role": "pv"}, {"c": "SPS", "f": "Zähler", "role": "grid", "inv": True}]},
        {"kind": "image", "img": img, "items": [{**v, "x": 10, "y": 90}]},
        {"kind": "alarms", "scope": "all"}]
    d, err = call(c, tok["ew"], "save_dashboard", name="Neu", tiles=tiles)
    assert err is None and d["tiles"] == len(tiles)
    lst, _ = call(c, tok["er"], "list_dashboards")
    got = lst["items"][0]["tiles"]
    assert {t["kind"] for t in got} == set(dashboard.KINDS) == set(lst["kinds"]) and lst["images"][0]["id"] == img
    for want, t in zip(tiles, got):
        for k, x in want.items():
            if k != "items":
                assert t[k] == x, (want, t)
        for wi, ti in zip(want.get("items", []), t.get("items", [])):
            assert wi.items() <= ti.items()
    # gelesene Kacheln lassen sich unverändert zurückschreiben
    d2, err = call(c, tok["ew"], "save_dashboard", id=d["id"], name="Neu", tiles=got)
    assert err is None and call(c, tok["er"], "list_dashboards")[0]["items"][0]["tiles"] == got
    _, err = call(c, tok["ew"], "save_dashboard", name="X", tiles=[{"kind": "multi"}])
    assert "Mindestens eine Variable" in err
    h = {"Authorization": "Bearer " + tok["er"]}
    assert len(c.get(f"/api/dashboards/{d['id']}/live", headers=h).json()["tiles"]) == len(tiles)
    assert c.post(f"/api/dashboards/{d['id']}/spark", json={}, headers=h).status_code == 200
    assert c.get(f"/api/dashboards/images/{img}", headers=h).status_code == 200


def test_ui_check_addresses_endpoint(env, monkeypatch):
    c, main, tok, cid = env
    monkeypatch.setattr(variables, "check_variables", lambda conn, pl: {1: "Unbekannte Adresse 'x'"})
    h = {"Authorization": f"Bearer {tok['ew']}"}
    r = c.post(f"/api/connections/{cid}/check-addresses", headers=h, json={"params": [{"a": 1}, {"a": 2}]})
    assert r.status_code == 200 and r.json() == {"checked": True, "errors": {"1": "Unbekannte Adresse 'x'"}}

    def offline(conn, pl):
        raise ConnectionError("Timeout zu 10.0.0.5, password=streng-geheim")
    monkeypatch.setattr(variables, "check_variables", offline)
    r = c.post(f"/api/connections/{cid}/check-addresses", headers=h, json={"params": [{"a": 1}]})
    assert r.json()["checked"] is False and "streng-geheim" not in r.text
    # Lese-Token darf das nicht (baut eine Verbindung zum Gerät auf)
    r = c.post(f"/api/connections/{cid}/check-addresses", headers={"Authorization": f"Bearer {tok['er']}"},
               json={"params": [{"a": 1}]})
    assert r.status_code == 403
    rows = store.db().execute("SELECT action FROM audit").fetchall()
    assert not any("check-addresses" in r[0] for r in rows)


def test_reload_symbols(env, monkeypatch):
    c, main, tok, cid = env
    s7 = store.create_connection({"name": "S7", "type": "s7plus", "enabled": True, "interval_s": 1,
                                  "measurement": "", "tags": {}, "params": {"host": "10.0.0.9"}})
    calls = []
    monkeypatch.setattr(main.manager, "reload_symbols", lambda i: calls.append(i) or i == s7)
    # MCP
    d, err = call(c, tok["ew"], "reload_symbols", connection="S7")
    assert d["ok"] and calls == [s7]
    d, err = call(c, tok["ew"], "reload_symbols", connection="SPS")      # http_json: keine Symboltabelle
    assert d is None and "no symbol table" in err
    assert "reload_symbols" not in tool_names(c, tok["er"])
    rows = [r[0] for r in store.db().execute("SELECT action FROM audit").fetchall()]
    assert "MCP: Symboltabelle neu geladen" in rows
    # Oberfläche/API
    h = {"Authorization": f"Bearer {tok['ew']}"}
    assert c.post(f"/api/connections/{s7}/reload-symbols", headers=h).json() == {"ok": True}
    assert c.post(f"/api/connections/{cid}/reload-symbols", headers=h).status_code == 400
    monkeypatch.setattr(main.manager, "reload_symbols", lambda i: False)
    assert c.post(f"/api/connections/{s7}/reload-symbols", headers=h).status_code == 409
    assert c.post(f"/api/connections/{s7}/reload-symbols",
                  headers={"Authorization": f"Bearer {tok['er']}"}).status_code == 403


def test_summary_and_stored(env, monkeypatch):
    c, main, tok, cid = env
    from app import api_v1
    store.create_target({"name": "Influx", "type": "influxdb", "enabled": True, "params": {}})
    calls = []

    async def fake_hist(tid, conn, meas, fields, s, e, points, agg="mean"):
        calls.append((conn, meas, tuple(fields), agg))
        data = {"Leistung": [[0, 10.0, 1.0, 50.0, 3], [3600_000, 20.0, 5.0, 80.0, 1]]}
        return {f: data.get(f, []) for f in fields}, 3600

    async def fake_ext(tid, conn, meas, fields, s, e):
        calls.append((conn, meas, tuple(fields), "extremes"))
        d = {"Leistung": {"n": 4, "mean": 12.5, "min": 1.0, "max": 80.0, "min_ms": 1000, "max_ms": 3_601_000}}
        return {f: d[f] for f in fields if f in d}

    async def fake_stored(tid, conn, meas, s, e):
        calls.append(("stored", conn, tuple(meas)))
        return [{"measurement": "SPS", "field": "Leistung", "last_ms": 1000},
                {"measurement": "SPS", "field": "Alt", "last_ms": 2000, "count": 7}]
    monkeypatch.setitem(api_v1._ctx, "history", fake_hist)
    monkeypatch.setitem(api_v1._ctx, "stored_fields", fake_stored)
    monkeypatch.setitem(api_v1._ctx, "extremes", fake_ext)
    assert "get_summary" in tool_names(c, tok["er"]) and "list_stored_variables" in tool_names(c, tok["er"])
    d, err = call(c, tok["er"], "get_summary", connection="SPS", start="-14d")
    assert err is None, err
    v = d["variables"]["Leistung"]
    assert v["n"] == 4 and v["min"] == 1 and v["max"] == 80 and v["mean"] == 12.5 and v["unit"] == "W"
    assert v["max_time"] == "1970-01-01T01:00:01.000Z"
    assert d["without_values"] == ["Zähler"] and calls[0][3] == "extremes"
    d, err = call(c, tok["er"], "list_stored_variables", connection="SPS")
    assert err is None, err
    by = {x["variable"]: x for x in d["items"]}
    assert by["Leistung"]["configured"] is True and by["Alt"]["configured"] is False and by["Alt"]["count"] == 7
    # gelöschte Variable direkt abfragen (Name wie gespeichert)
    calls.clear()
    d, err = call(c, tok["er"], "get_history", connection="SPS", variables=["Alt"], measurement="SPS")
    assert err is None and calls[0][:3] == ("SPS", "SPS", ("Alt",))
    # ohne measurement bleibt es bei den angelegten Variablen
    d, err = call(c, tok["er"], "get_history", connection="SPS", variables=["Alt"])
    assert d is None and "not found" in err
    # alte Verbindung, die es nicht mehr gibt: nur mit measurement
    d, err = call(c, tok["er"], "list_stored_variables", connection="WP alt")
    assert d is None and "not found" in err
    d, err = call(c, tok["er"], "list_stored_variables", connection="WP alt", measurement="waermepumpe")
    assert err is None and calls[-1] == ("stored", "WP alt", ("waermepumpe",))


def test_siemens_pac_templates(env, monkeypatch):
    """Eingebaute Gerätevorlagen sind über MCP wählbar und liefern fertige Parameter samt Einheit und Faktor."""
    from app.plugins.modbus_tcp import ModbusTcpPlugin
    c, main, tok, cid = env
    monkeypatch.setattr(ModbusTcpPlugin, "connect", lambda self: None)   # kein Gerät nötig, die Liste ist eingebaut
    name = "Siemens SENTRON PAC2200 / PAC2200CLP"
    info, err = call(c, tok["ar"], "list_connection_types", type="modbus_tcp")
    assert not err and name in json.dumps(info, ensure_ascii=False)
    res, err = call(c, tok["aw"], "create_connection", name="PAC", type="modbus_tcp",
                    params={"host": "127.0.0.1", "template": name})
    assert not err, err
    items, err = call(c, tok["aw"], "browse_connection", connection="PAC", search="bezug_t1")
    assert not err, err
    first = next(i for i in items["items"] if i["name"] == "bezug_t1")
    assert first["params"]["address"] == 801 and first["scale"] == 0.001 and first["unit"] == "kWh"


def test_record_status(env):
    """Verbindungsstatus: einschalten, in den Listen erkennbar, nur sinnvolle Felder änderbar."""
    c, main, tok, cid = env
    assert call(c, tok["ar"], "get_connection", connection="SPS")[0]["record_status"] is False
    d, err = call(c, tok["ew"], "update_connection", connection="SPS", record_status=True)
    assert not err and d["changed"] == ["record_status"]
    call(c, tok["ew"], "update_connection", connection="SPS", interval_s=10)   # ohne Angabe bleibt es dabei
    assert call(c, tok["ar"], "get_connection", connection="SPS")[0]["record_status"] is True
    d, _ = call(c, tok["ar"], "list_variables", connection="SPS", search=store.STATUS_NAME)
    assert d["items"][0]["connection_status"] is True
    d, _ = call(c, tok["ew"], "update_variables", connection="SPS",
                changes=[{"variable": store.STATUS_NAME, "scale": 2}, {"variable": store.STATUS_NAME, "name": "SPS_da"}])
    assert [x["variable"] for x in d["changed"]] == [store.STATUS_NAME] and "scale" in d["skipped"][0]["reason"]
    d, err = call(c, tok["ew"], "create_connection", name="Neu", type="simulator", record_status=True)
    assert not err and store.records_status(d["id"])


def test_folder(env):
    """Ordner im Gerätebaum: anlegen, suchen, ändern, leeren."""
    c, main, tok, cid = env
    d, err = call(c, tok["ew"], "create_connection", name="Neu", type="simulator", folder=["Werk 1", "Halle 2"])
    assert not err and store.get_connection(d["id"])["folder"] == ["Werk 1", "Halle 2"]
    rows, _ = call(c, tok["ar"], "list_connections", search="halle 2")
    assert [(x["name"], x["folder"]) for x in (rows["items"] if isinstance(rows, dict) else rows)] == [("Neu", ["Werk 1", "Halle 2"])]
    d, err = call(c, tok["ew"], "update_connection", connection="SPS", folder=["Werk 1"])
    assert not err and d["changed"] == ["folder"]
    call(c, tok["ew"], "update_connection", connection="SPS", interval_s=10)   # ohne Angabe bleibt es dabei
    assert call(c, tok["ar"], "get_connection", connection="SPS")[0]["folder"] == ["Werk 1"]
    assert call(c, tok["ew"], "update_connection", connection="SPS", folder=["a", "b", "c", "d", "e"])[1]
    call(c, tok["ew"], "update_connection", connection="SPS", folder=[])
    assert store.get_connection(cid)["folder"] == []


# ---------------------------------------------------------------- Alarm- und Anomalie-Regeln
RULE_WRITES = {"save_alarm": {"name": "X", "connection": "SPS", "variable": "Leistung", "condition": ">", "limit": 1},
               "save_anomaly": {"name": "X", "connection": "SPS", "variable": "Leistung"},
               "learn_anomaly": {"id": "abc"}}


def _audit_rows():
    return [tuple(r) for r in store.db().execute("SELECT username, action, detail FROM audit ORDER BY id").fetchall()]


def test_rule_tools_rights(env):
    """Wie in der Oberfläche (/api/notify nur Admin): Bearbeiter weder lesen noch schreiben, Lese-Token nur lesen."""
    from app import alarms, anomaly
    c, main, tok, cid = env
    for t, args in RULE_WRITES.items():
        assert t not in tool_names(c, tok["ar"])
        for who, text in (("ar", "write access"), ("er", "write access"), ("ew", "only available for admins")):
            d, err = call(c, tok[who], t, **args)
            assert d is None and text in err, (t, who, err)
    for who in ("er", "ew"):
        assert "get_anomalies" not in tool_names(c, tok[who])
        d, err = call(c, tok[who], "get_anomalies")
        assert d is None and "admins" in err
    assert call(c, tok["ar"], "get_anomalies")[0]["items"] == []
    assert alarms.get_rules() == [] and anomaly.get_rules() == []


def test_save_alarm(env):
    from app import alarms
    c, main, tok, cid = env
    vid = store.list_variables(cid)[0]["id"]
    d, err = call(c, tok["aw"], "save_alarm", name="Zu viel", connection="SPS", variable="Leistung", condition=">",
                  limit=3000, hysteresis=50, delay_min=5, window_from="10:00", window_to="16:00")
    assert err is None and d["condition"] == "> 3000 W (Hysterese 50 W)"
    rid = d["id"]
    assert call(c, tok["er"], "get_alarms")[0][0]["id"] == rid
    mon = main.notifications.watch.monitor
    mon.alarms.st[rid] = {"since": None, "active": True, "alerted": 1.0, "came": 1.0, "last_ok": None}
    d, err = call(c, tok["aw"], "save_alarm", id=rid, limit=2500)
    assert err is None and rid not in mon.alarms.st          # Zustand beginnt von vorn
    r, = alarms.get_rules()
    assert r == {"id": rid, "name": "Zu viel", "enabled": True, "vid": vid, "op": ">", "limit": 2500.0, "hyst": 50.0,
                 "delay_min": 5.0, "window_from": "10:00", "window_to": "16:00"}
    d, err = call(c, tok["aw"], "save_alarm", id=rid, enabled=False, window_from="", window_to="")
    r, = alarms.get_rules()
    assert err is None and not r["enabled"] and r["window_from"] == "" and r["limit"] == 2500
    # Textvergleich und „kein neuer Wert“
    d, err = call(c, tok["aw"], "save_alarm", name="Text", connection="SPS", variable="Zähler", condition="!=", limit="OK")
    assert err is None and d["condition"] == "!= OK"
    d, err = call(c, tok["aw"], "save_alarm", name="Still", connection="SPS", variable="Zähler", condition="stale", delay_min=10)
    assert err is None
    before = alarms.get_rules()
    bad = [(dict(id=rid, connection="SPS", variable="Gibtsnicht"), "not found"),
           (dict(id=rid, connection="Nirgends", variable="Leistung"), "not found"),
           (dict(id=rid, variable="Leistung"), "together"),
           (dict(id="deadbeef", limit=1), "not found"),
           (dict(id=rid, limit=2500), "Nothing to change"),
           (dict(id=rid, limit="warm"), "Grenzwert: keine gültige Zahl"),
           (dict(id=rid, window_from="10:00"), "Zeitfenster"),
           (dict(id=rid, window_from="25:00", window_to="26:00"), "window_from"),
           (dict(id=rid, hysteresis=-1), "hysteresis"),
           (dict(id=rid, condition="~"), "condition"),
           (dict(connection="SPS", variable="Leistung", condition=">", limit=1), "needs a name"),
           (dict(name="N", condition=">", limit=1), "needs connection"),
           (dict(name="N", connection="SPS", variable="Leistung"), "needs a condition"),
           (dict(name="N", connection="SPS", variable="Leistung", condition=">"), "Grenzwert"),
           (dict(name="N", connection="SPS", variable="Leistung", condition="stale"), "Verzögerung"),
           (dict(name="Zu viel", connection="SPS", variable="Leistung", condition=">", limit=1), f"pass id '{rid}'")]
    for args, text in bad:
        d, err = call(c, tok["aw"], "save_alarm", **args)
        assert d is None and text in err, (args, err)
    assert alarms.get_rules() == before
    rows = _audit_rows()
    assert ("admin (Token „aw“)", "MCP: Alarm angelegt", "Zu viel") in rows
    assert ("admin (Token „aw“)", "MCP: Alarm geändert", "Zu viel: limit") in rows
    assert sum(r[1].startswith("MCP: Alarm") for r in rows) == 5


def test_save_anomaly(env):
    from app import anomaly, notify
    c, main, tok, cid = env
    v1, v2 = (v["id"] for v in store.list_variables(cid))
    notify.save_cfg({**notify.get_cfg(), "channels": [
        {"id": "a", "name": "Bot", "type": "telegram", "enabled": True, "params": {"token": "streng-geheim", "chat_id": "42"}},
        {"id": "b", "name": "Aus", "type": "telegram", "enabled": False, "params": {"token": "streng-geheim", "chat_id": "42"}}]})
    # die Regel aus der Anforderung
    d, err = call(c, tok["aw"], "save_anomaly", name="Wärmepumpe taktet", connection="SPS", variable="Leistung", mode="cycles",
                  slot_min=120, on_above=400, sensitivity=3, slots=1)
    assert err is None, err
    rid = d["id"]
    want = {"id": rid, "name": "Wärmepumpe taktet", "enabled": True, "vid": v1, "mode": "cycles", "ref_vid": None,
            "ref_min": 0.0, "on_above": 400.0, "slot_min": 120, "profile": "day", "direction": "high", "k": 3.0,
            "min_dev": None, "slots": 1, "learn_days": 28, "min_samples": 5, "window_from": "", "window_to": ""}
    assert anomaly.get_rules() == [want]
    d, _ = call(c, tok["ar"], "get_anomalies")
    it, = d["items"]
    assert it["status"] == "lernt" and it["learn_pct"] == 0 and it["on_above"] == 400 and it["variable"] == "Leistung"
    assert d["notifications"] == {"enabled": True, "active_channels": 1} and "streng-geheim" not in json.dumps(d)
    # ändern: nur die angegebenen Felder; min_dev lässt sich wieder auf automatisch stellen
    d, err = call(c, tok["aw"], "save_anomaly", id=rid, min_dev=2.5)
    assert d["learning_restarts"] is False and anomaly.get_rules() == [{**want, "min_dev": 2.5}]
    d, err = call(c, tok["aw"], "save_anomaly", id=rid, min_dev="auto")
    assert err is None and anomaly.get_rules() == [want]
    assert "Nothing to change" in call(c, tok["aw"], "save_anomaly", id=rid, min_dev="auto")[1]
    d, err = call(c, tok["aw"], "save_anomaly", id=rid, on_above=500)
    assert d["learning_restarts"] is True
    d, err = call(c, tok["aw"], "save_anomaly", id=rid, enabled=False)
    assert err is None and call(c, tok["ar"], "get_anomalies", id=rid)[0]["items"][0]["status"] == "aus"
    # Bezugsvariable setzen und wieder entfernen
    d, err = call(c, tok["aw"], "save_anomaly", name="PV", connection="SPS", variable="Leistung", ref_connection="SPS",
                  ref_variable="Zähler", ref_min=50)
    pv = d["id"]
    r = anomaly.get_rules()[-1]
    assert (r["ref_vid"], r["ref_min"], r["direction"], r["slot_min"]) == (v2, 50, "both", 60)
    assert call(c, tok["ar"], "get_anomalies", id=pv)[0]["items"][0]["ref_variable"] == "Zähler"
    assert call(c, tok["aw"], "save_anomaly", id=pv, ref_variable="")[1] is None
    assert anomaly.get_rules()[-1]["ref_vid"] is None
    before = anomaly.get_rules()
    for args, text in [(dict(id=rid, slot_min=15), "Raster: erlaubt 60/120/240 min"),
                       (dict(id=rid, sensitivity=0), "sensitivity"),
                       (dict(id=rid, min_dev=-1), "Mindestabweichung"),
                       (dict(id=rid, connection="SPS", variable="Gibtsnicht"), "not found"),
                       (dict(id=pv, ref_connection="SPS", ref_variable="Leistung"), "Bezugsvariable"),
                       (dict(id=pv, ref_variable="Zähler"), "together"),
                       (dict(id="deadbeef", slots=2), "not found"),
                       (dict(name="PV", connection="SPS", variable="Leistung"), "already exists")]:
        d, err = call(c, tok["aw"], "save_anomaly", **args)
        assert d is None and text in err, (args, err)
    assert anomaly.get_rules() == before
    rows = _audit_rows()
    assert ("admin (Token „aw“)", "MCP: Anomalie-Regel angelegt", "Wärmepumpe taktet") in rows
    assert ("admin (Token „aw“)", "MCP: Anomalie-Regel geändert", "Wärmepumpe taktet: on_above") in rows


def test_learn_anomaly(env, monkeypatch):
    """Anlernen aus der Datenbank: 2 Starts je 2 h, danach stehen Profil und üblicher Bereich zur Verfügung."""
    import app.targets as tmod
    c, main, tok, cid = env
    fail = []

    class Fake:
        supports_history = True

        def __init__(self, params):
            pass

        def history(self, meas, conn, fields, start, end, bucket_s, agg="mean"):
            if fail:
                raise RuntimeError("login failed password=streng-geheim")
            assert (conn, fields, bucket_s, agg) == ("SPS", ["Leistung"], 60, "max")
            return {"Leistung": [[t * 1000, 900 if t % 3600 < 1200 else 50]
                                 for t in range(int(start // 60 + 1) * 60, int(end), 60)]}

        def close(self):
            pass

    monkeypatch.setitem(tmod.TARGET_TYPES, "fake", Fake)
    rid = call(c, tok["aw"], "save_anomaly", name="WP", connection="SPS", variable="Leistung", mode="cycles", slot_min=120,
               on_above=400, learn_days=7)[0]["id"]
    d, err = call(c, tok["aw"], "learn_anomaly", id=rid)
    assert d is None and "No database" in err
    store.create_target({"name": "F", "type": "fake", "enabled": True, "params": {}})
    d, err = call(c, tok["aw"], "learn_anomaly", id=rid)
    assert err is None, err
    assert d["database"] == "F" and d["learn_pct"] == 100 and d["samples"] >= 6 * 12
    it = call(c, tok["ar"], "get_anomalies", id=rid)[0]["items"][0]
    assert it["status"] == "lernt" and it["learn_pct"] == 100   # scharf, aber noch kein Raster abgeschlossen
    assert len(it["profile"]) == 12 and it["profile"][1][:2] == ["02:00", 2] and it["profile"][1][2] is None
    assert it["profile"][1][3] >= 4
    assert "not found" in call(c, tok["aw"], "learn_anomaly", id="deadbeef")[1]
    assert "not found" in call(c, tok["aw"], "learn_anomaly", id=rid, target=99)[1]
    fail.append(1)
    d, err = call(c, tok["aw"], "learn_anomaly", id=rid)
    assert d is None and "RuntimeError" in err and "streng-geheim" not in err
    assert call(c, tok["ar"], "get_anomalies", id=rid)[0]["items"][0]["learn_pct"] == 100   # Profil bleibt
    assert [r[1:] for r in _audit_rows()][-1][0] == "MCP: Anomalie-Regel angelernt"
