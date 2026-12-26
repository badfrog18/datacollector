"""Gemeinsame Antworten für viele Nutzer: Zwischenspeicher müssen Änderungen sofort sehen und Rechte beachten."""
import gzip
import json
import os
import sys
import threading
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import auth, dash_data, dashboard, store  # noqa: E402
from app.web import dashboards, dbquery, fastjson  # noqa: E402


def req(enc=""):
    return SimpleNamespace(headers={"accept-encoding": enc} if enc else {})


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    dash_data.cache_clear()
    dashboards._spark_cache.clear()
    main.load_plugins()
    c = TestClient(main.app)
    c.tok = {}
    for role in ("admin", "betrachter"):
        uid = auth.create_user({"username": role, "pw_hash": "x", "role": role})
        c.tok[role] = {"Cookie": "dc_session=" + auth.new_session(uid), "X-DC": "1"}
    c.tid = store.create_target({"name": "Intern", "type": "sqlite", "enabled": True, "params": {}})
    c.cid = store.create_connection({"name": "A", "type": "simulator", "enabled": False, "interval_s": 60, "params": {}})
    c.vid = store.create_variable(c.cid, {"name": "x", "params": {}, "unit": "W"})
    yield c
    main.manager.stop(c.cid)


# ------------------------------------------------------------------ fastjson
def test_encode_special_values():
    assert json.loads(fastjson.encode({1: float("nan"), "a": [float("inf"), 1.5, "ä"], "t": (1, None, True)})) == \
        {"1": None, "a": [None, 1.5, "ä"], "t": [1, None, True]}
    fastjson.encode({"a": "\ud800"})   # einzelnes Surrogat darf nicht scheitern


@pytest.mark.parametrize("enc,zipped", [("gzip, deflate, br", True), ("", False), ("br", False), ("gzip;q=0", False),
                                        ("gzip;q=0.5", True), ("gzip;q=0, br", False)])
def test_gzip_only_if_accepted(enc, zipped):
    data = {"v": "x" * 5000}
    r = fastjson.respond(req(enc), data)
    assert (r.headers.get("content-encoding") == "gzip") is zipped and r.headers["vary"] == "Accept-Encoding"
    assert json.loads(gzip.decompress(r.body) if zipped else r.body) == data


def test_small_body_not_compressed():
    assert "content-encoding" not in fastjson.respond(req("gzip"), {"a": 1}).headers


def test_shared_builds_once_for_parallel_calls():
    s, n = fastjson.Shared(60), []

    def make():
        n.append(1)
        time.sleep(0.05)
        return {"n": len(n)}
    ts = [threading.Thread(target=s.get, args=("k", make)) for _ in range(10)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(n) == 1
    s.get("anderer", make)
    assert len(n) == 2
    s.ttl = 0
    s.get("anderer", make)
    assert len(n) == 3


def test_shared_error_not_kept():
    s = fastjson.Shared(60)
    with pytest.raises(RuntimeError):
        s.get(1, lambda: (_ for _ in ()).throw(RuntimeError("x")))
    assert s.get(1, lambda: 5).raw == b"5"


# ------------------------------------------------------------------ Zwischenspeicher und Änderungen
def test_var_index_follows_changes(client):
    a = dashboard.var_index()
    assert dashboard.var_index() is a and set(a) == {("A", "x")}
    store.update_variable(client.vid, {"unit": "kW"})
    assert dashboard.var_index()[("A", "x")][1]["unit"] == "kW"
    store.update_connection(client.cid, {"name": "B"})
    assert set(dashboard.var_index()) == {("B", "x")}
    v2 = store.create_variable(client.cid, {"name": "y", "params": {}})
    assert ("B", "y") in dashboard.var_index()
    store.delete_variable(v2)
    assert ("B", "y") not in dashboard.var_index()
    store.reopen()
    assert set(dashboard.var_index()) == {("B", "x")}
    store.delete_connection(client.cid)
    assert dashboard.var_index() == {}


def test_connections_follow_changes_and_stay_masked(client):
    h = client.tok["admin"]
    assert [v["name"] for v in client.get("/api/connections", headers=h).json()[0]["variables"]] == ["x"]
    assert client.post(f"/api/connections/{client.cid}/variables", json={"name": "neu", "params": {}}, headers=h).status_code == 200
    assert [v["name"] for v in client.get("/api/connections", headers=h).json()[0]["variables"]] == ["neu", "x"]
    store.create_connection({"name": "M", "type": "mqtt", "params": {"host": "h", "password": "streng-geheim"}})
    r = client.get("/api/connections", headers=h)
    assert len(r.json()) == 2 and "streng-geheim" not in r.text
    assert client.get("/api/connections", headers=client.tok["betrachter"]).status_code == 403


def test_status_sees_start_and_stop_at_once(client):
    h, cid = client.tok["admin"], str(client.cid)
    run = lambda: client.get("/api/status", headers=h).json()["connections"][cid]["running"]  # noqa: E731
    assert run() is False
    client.post(f"/api/connections/{cid}/start", headers=h)
    assert run() is True
    client.post(f"/api/connections/{cid}/stop", headers=h)
    assert run() is False
    assert client.get("/api/status", headers=client.tok["betrachter"]).status_code == 403
    assert client.get("/api/status").status_code == 401


def _dash(shared=True):
    d = dashboard.clean({"name": "D", "target": store.list_targets()[0]["id"], "shared": shared,
                         "tiles": [{"kind": "spark", "c": "A", "f": "x"}]}, {store.list_targets()[0]["id"]})
    dashboard.save_all([d])
    return d


def test_spark_shared_but_rights_checked(client, monkeypatch):
    calls = []

    async def hist(tid, c, m, fields, *a, **k):
        calls.append(fields)
        return {"x": [[1000, 2.0]]}, 1
    monkeypatch.setattr(dbquery, "history", hist)
    d = _dash()
    url = f"/api/dashboards/{d['id']}/spark"
    get = lambda role: client.post(url, json={}, headers=client.tok[role])  # noqa: E731
    assert get("admin").json() == get("betrachter").json() and len(calls) == 1
    dashboard.save_all([{**d, "shared": False}])
    assert get("betrachter").status_code == 404 and get("admin").status_code == 200
    d["tiles"][0]["range_s"] = 86400            # geänderte Kachel: sofort neu
    dashboard.save_all([d])
    assert get("admin").status_code == 200 and len(calls) == 2
    store.update_variable(client.vid, {"measurement": "neu"})
    get("admin")
    assert len(calls) == 3
    assert not dashboards._spark_locks


def test_spark_error_kept_only_briefly(client, monkeypatch):
    from fastapi import HTTPException

    async def bad(*a, **k):
        raise HTTPException(504, "Abfrage dauert zu lange")
    monkeypatch.setattr(dbquery, "history", bad)
    d = _dash()
    t0 = time.monotonic()
    assert client.post(f"/api/dashboards/{d['id']}/spark", json={}, headers=client.tok["admin"]).json()["error"]
    until = next(iter(dashboards._spark_cache.values()))[0]
    assert until - t0 < dashboards.SPARK_ERR_TTL_S + 2


def test_keep_alive_longer_than_dashboard_poll():
    from app.run import KEEP_ALIVE_S
    assert KEEP_ALIVE_S > 60


# ------------------------------------------------------------------ Umlaute in Geheimnissen
def test_umlauts_in_secrets_are_wrong_not_an_error(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    monkeypatch.setattr(auth, "_SETUP_CODE", "ABCD-1234")
    auth.cleared("setup:testclient")
    c = TestClient(main.app, raise_server_exceptions=False)
    body = {"code": "ÄÖÜ-ß", "username": "chef", "password": "geheim123"}
    r = c.post("/api/setup", json=body, headers={"X-DC": "1"})
    assert r.status_code == 400 and "Einrichtungscode falsch" in r.json()["detail"]
    auth.cleared("setup:testclient")
    monkeypatch.setattr(auth, "ENV_PASS", "Schlüssel99")
    assert auth.login("admin", "Schlüssel99")["role"] == "admin"
    with pytest.raises(auth.LoginError):
        auth.login("Müller", "falsch")
