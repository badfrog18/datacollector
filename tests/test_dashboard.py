"""Tests für die Dashboards (app/dashboard.py und /api/dashboards).

Ausführen:  python -m pytest tests/test_dashboard.py
"""
import base64
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import auth, dashboard, store  # noqa: E402


# ---------- Prüfen/Normieren ----------
def test_clean_defaults_and_limits():
    d = dashboard.clean({"name": " Haus ", "tiles": [
        {"kind": "gauge", "c": "PV", "f": "PAC", "w": 9, "h": 0, "dec": 12, "range_s": 5},
        {"kind": "spark", "c": "PV", "f": "PAC", "min": "1,5", "max": "", "range_s": 86400},
    ]}, set())
    assert d["name"] == "Haus" and d["target"] is None and d["shared"] is True
    assert len(d["id"]) == 8
    g, s = d["tiles"]
    assert (g["w"], g["h"], g["dec"], g["min"], g["max"], g["range_s"]) == (4, 1, 6, 0.0, 100.0, 3600)
    assert s["min"] == 1.5 and s["max"] is None and s["range_s"] == 86400
    assert g["id"] != s["id"]


@pytest.mark.parametrize("tile,msg", [
    ({"kind": "x", "c": "a", "f": "b"}, "Kacheltyp"),
    ({"kind": "value", "c": "", "f": "b"}, "Variable wählen"),
    ({"kind": "value", "c": "a", "f": "b", "min": "abc"}, "Zahlen"),
    ({"kind": "value", "c": "a", "f": "b", "lo": "nan"}, "Zahlen"),
    ({"kind": "gauge", "c": "a", "f": "b", "min": 5, "max": 5}, "kleiner"),
    ({"kind": "value", "c": "a", "f": "zz"}, "nicht gefunden"),
])
def test_clean_errors(tile, msg):
    with pytest.raises(ValueError, match=msg):
        dashboard.clean({"name": "x", "tiles": [tile]}, set(), {("a", "b")})


def test_clean_target_and_tile_limit():
    with pytest.raises(ValueError, match="Datenbank"):
        dashboard.clean({"name": "x", "target": 7}, {1})
    assert dashboard.clean({"name": "x", "target": "1"}, {1})["target"] == 1
    with pytest.raises(ValueError, match="Höchstens"):
        dashboard.clean({"name": "x", "tiles": [{"c": "a", "f": "b"}] * (dashboard.MAX_TILES + 1)}, set())


def test_live_states():
    idx = {("C", "a"): ({"id": 1, "interval_s": 5}, {"id": 10, "name": "a", "enabled": True}),
           ("C", "b"): ({"id": 1, "interval_s": 5}, {"id": 11, "name": "b", "enabled": True}),
           ("C", "c"): ({"id": 1, "interval_s": 5}, {"id": 12, "name": "c", "enabled": True})}
    now = 1000.0
    st = {1: {"running": True, "values": {"10": {"value": 3.5, "ts": now - 2}, "11": {"value": None, "error": "x", "ts": now},
                                          "12": {"value": 1, "ts": now - 600}}}}
    d = {"tiles": [{"id": i, "c": "C", "f": f} for i, f in (("1", "a"), ("2", "b"), ("3", "c"), ("4", "zz"))]}
    orig = dashboard.var_index
    dashboard.var_index = lambda: idx
    try:
        r = dashboard.live(d, st, lambda v: "W", now)
    finally:
        dashboard.var_index = orig
    assert r["1"] == {"value": 3.5, "ts": now - 2, "unit": "W", "state": "ok"}
    assert r["2"]["state"] == "error" and r["3"]["state"] == "stale" and r["4"] == {"state": "missing"}


# ---------- HTTP ----------
@pytest.fixture()
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    store.db()
    from app import main
    for name, role in (("admin", "admin"), ("bea", "bearbeiter"), ("bet", "betrachter")):
        auth.create_user({"username": name, "display": name, "pw_hash": auth.hash_pw("geheim123"), "role": role})
    cid = store.create_connection({"name": "PV", "type": "simulator", "enabled": False, "interval_s": 5, "params": {}})
    store.create_variable(cid, {"name": "PAC", "params": {}, "unit": "W"})
    monkeypatch.setattr(main.manager, "status", lambda: {cid: {"running": True, "state": "verbunden", "values": {
        str(store.list_variables(cid)[0]["id"]): {"value": 1234.5, "error": None, "ts": time.time()}}}})
    yield TestClient(main.app)
    if store._db is not None:
        store._db.close()
    store._db = None


def H(user):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:geheim123".encode()).decode()}


def test_http_rights_and_live(client):
    tile = {"kind": "value", "c": "PV", "f": "PAC"}
    assert client.post("/api/dashboards", json={"name": "Haus", "tiles": [tile]}, headers=H("bet")).status_code == 403
    r = client.post("/api/dashboards", json={"name": "Haus", "tiles": [tile]}, headers=H("bea"))
    assert r.status_code == 200, r.text
    d = r.json()
    r = client.post("/api/dashboards", json={"name": "Geheim", "shared": False, "tiles": []}, headers=H("admin"))
    hid = r.json()["id"]
    assert client.post("/api/dashboards", json={"name": "haus"}, headers=H("admin")).status_code == 400   # Name doppelt
    assert client.post("/api/dashboards", json={"name": "X", "tiles": [{"c": "PV", "f": "nix"}]}, headers=H("admin")).status_code == 400

    lst = client.get("/api/dashboards", headers=H("bet")).json()
    assert [x["name"] for x in lst["items"]] == ["Haus"] and lst["can_edit"] is False and "targets" not in lst
    assert len(client.get("/api/dashboards", headers=H("bea")).json()["items"]) == 2
    assert client.get(f"/api/dashboards/{hid}/live", headers=H("bet")).status_code == 404

    live = client.get(f"/api/dashboards/{d['id']}/live", headers=H("bet")).json()["tiles"]
    assert live[d["tiles"][0]["id"]]["value"] == 1234.5 and live[d["tiles"][0]["id"]]["unit"] == "W"
    sp = client.post(f"/api/dashboards/{d['id']}/spark", json={}, headers=H("bet")).json()
    assert sp["series"] == {} and "Datenbank" in sp["info"]

    assert client.get("/dashboard", headers=H("bet")).status_code == 200
    assert client.delete(f"/api/dashboards/{d['id']}", headers=H("bet")).status_code == 403
    assert client.delete(f"/api/dashboards/{d['id']}", headers=H("bea")).status_code == 200
    assert client.delete(f"/api/dashboards/{d['id']}", headers=H("bea")).status_code == 404


def test_http_pwa_public(client):
    r = client.get("/manifest.webmanifest")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/manifest+json")
    assert r.json()["start_url"] == "/dashboard"
    r = client.get("/sw.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]
    for ic in ("/static/icon-192.png", "/static/icon-512.png"):
        assert client.get(ic).status_code == 200


def test_export_import_roundtrip(client):
    client.post("/api/dashboards", json={"name": "Haus", "tiles": [{"kind": "gauge", "c": "PV", "f": "PAC", "max": 10000}]},
                headers=H("admin"))
    data = store.export_all()
    assert data["dashboards"][0]["tiles"][0]["max"] == 10000
    store.set_setting("dashboards", {"items": []})
    store.import_all(data, replace=True)
    items = dashboard.load()
    assert items[0]["name"] == "Haus" and items[0]["tiles"][0]["c"] == "PV"
