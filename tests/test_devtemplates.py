"""Eigene Gerätevorlagen: Prüfung beim Import, Erzeugen aus Verbindung, Adressierung, HTTP-API."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.web import guard  # noqa: E402
from app import devtemplates as dt, store  # noqa: E402
from app.plugins import load_plugins  # noqa: E402
from app.plugins import _modbus_templates as mt  # noqa: E402

load_plugins()


def tpl(**kw):
    base = {"format": dt.FORMAT, "version": 1, "name": "Mein Zähler", "type": "modbus_tcp",
            "variables": [{"name": "leistung", "label": "Leistung [W]", "unit": "W", "scale": 0.1,
                           "params": {"register_type": "Input Register (FC4)", "address": 12, "datatype": "FLOAT32",
                                      "byte_order": "CDAB (Word Swap)"}}]}
    base.update(kw)
    return base


def test_valid_roundtrip():
    t, notes = dt.validate(tpl())
    assert not notes and t["variables"][0]["params"]["address"] == 12 and t["variables"][0]["unit"] == "W"
    t2, _ = dt.parse(json.dumps(dt.export({**t, "id": "x"})).encode())
    assert t2 == t


def test_all_builtin_templates_export_valid():
    for name in mt.TEMPLATES:
        t, notes = dt.validate(dt.from_builtin(name))
        assert not notes and len(t["variables"]) == len(mt.TEMPLATES[name]), name


@pytest.mark.parametrize("bad, msg", [
    ({"format": "x"}, "format"),
    ({"version": 99}, "neuere"),
    ({"type": "gibtsnicht"}, "Verbindungstyp"),
    ({"type": "postgres"}, "SQL"),
    ({"name": ""}, "Name fehlt"),
    ({"variables": []}, "keine Variablen"),
    ({"variables": [{"name": "a b", "params": {"address": 1}}]}, "unzulässige"),
    ({"variables": [{"name": "a", "params": {"address": 70000}}]}, "65535"),
    ({"variables": [{"name": "a", "params": {"address": 1, "datatype": "EVIL"}}]}, "nicht erlaubt"),
    ({"variables": [{"name": "a", "params": {}}]}, "fehlt"),
    ({"variables": [{"name": "a", "params": {"address": 1}, "scale": float("nan")}]}, "Bereich"),
    ({"variables": [{"name": "a", "params": {"address": 1}, "unit": "<script>"}]}, "unzulässige"),
    ({"variables": [{"name": "a", "params": {"address": 1}}, {"name": "a", "params": {"address": 2}}]}, "doppelt"),
    ({"variables": [{"name": "a", "params": {"address": 1}, "meter": {"kind": "rm -rf"}}]}, "Zählerart"),
])
def test_invalid_rejected(bad, msg):
    with pytest.raises(dt.TemplateError, match=msg):
        dt.validate(tpl(**bad))


def test_secrets_and_unknown_params_dropped():
    t, notes = dt.validate(tpl(type="mqtt", variables=[{"name": "t", "params": {
        "topic": "haus/temp", "password": "geheim", "api_token": "x", "__class__": "y"}}]))
    assert t["variables"][0]["params"] == {"topic": "haus/temp"}
    assert "password" in notes[0] and "api_token" in notes[0]


def test_file_limits():
    with pytest.raises(dt.TemplateError, match="zu groß"):
        dt.parse(b" " * (dt.MAX_BYTES + 1))
    with pytest.raises(dt.TemplateError, match="JSON"):
        dt.parse(b"{nope")
    with pytest.raises(dt.TemplateError, match="JSON"):
        dt.parse(b"[" * 100000 + b"]" * 100000)
    with pytest.raises(dt.TemplateError, match="Objekt"):
        dt.parse(b"[1, 2]")


def test_from_connection_1based_and_apply():
    conn = {"type": "modbus_tcp", "params": {"host": "10.0.0.5", "address_base": "1-basiert",
                                            "byte_order": "CDAB (Word Swap)", "password": "x"}}
    vs = [{"name": "p", "params": {"address": 101, "sf_address": 105, "datatype": "INT16",
                                   "byte_order": "wie Verbindung"}, "scale": 1, "offset": 0, "unit": "W",
           "meter": {}, "write": {}}]
    t = dt.from_connection(conn, vs, "Test")
    p = t["variables"][0]["params"]
    assert p["address"] == 100 and p["sf_address"] == 104 and p["byte_order"] == "CDAB (Word Swap)"
    assert "10.0.0.5" not in json.dumps(t)
    rtu = {"type": "modbus_rtu", "params": {"address_base": "0-basiert"}}
    assert dt.items_for(t, rtu)[0]["params"]["address"] == 100
    assert dt.items_for(t, {"type": "modbus_tcp", "params": {"address_base": "1-basiert"}})[0]["params"]["address"] == 101
    with pytest.raises(dt.TemplateError):
        dt.items_for(t, {"type": "mqtt", "params": {}})


# ---------- HTTP ----------
@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    store.db()
    from fastapi.testclient import TestClient
    from app import main
    from app import auth
    monkeypatch.setattr(main.manager, "restart_if_running", lambda cid: None)
    auth.create_user({"username": "admin", "role": "admin", "pw_hash": auth.hash_pw("Sehr-geheim-123")})
    uid = auth.create_user({"username": "edit", "role": "bearbeiter"})
    vid = auth.create_user({"username": "view", "role": "betrachter"})
    c = TestClient(main.app, headers={"X-DC": "1"})
    c.cookies.set(guard.COOKIE, auth.new_session(uid))
    c.viewer = auth.new_session(vid)
    yield c
    store._db.close()
    store._db = None


def test_http_flow(client):
    cid = store.create_connection({"name": "WR", "type": "modbus_tcp", "params": {"host": "1.2.3.4", "address_base": "0-basiert"}})
    store.create_variable(cid, {"name": "ac", "params": {"register_type": "Holding Register (FC3)", "address": 40083,
                                                       "datatype": "INT16"}, "scale": 1, "offset": 0, "unit": "W"})
    r = client.post(f"/api/connections/{cid}/device-template", json={"name": "Mein WR"})
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    plug = {p["type_id"]: p for p in client.get("/api/plugins").json()}
    opts = next(f for f in plug["modbus_rtu"]["connection_fields"] if f["key"] == "template")["options"]
    assert dt.PREFIX + "Mein WR" in opts
    assert plug["postgres"]["templates"] is False

    exp = client.get(f"/api/device-templates/{tid}/export")
    assert exp.status_code == 200 and "attachment" in exp.headers["content-disposition"]
    data = exp.json()
    assert data["format"] == dt.FORMAT and "1.2.3.4" not in exp.text
    r = client.post("/api/device-templates/import", content=json.dumps(data))
    assert r.status_code == 200 and r.json()["name"] == "Mein WR (2)"
    assert client.post("/api/device-templates/import", content=b"{}").status_code == 400

    cid2 = store.create_connection({"name": "WR2", "type": "modbus_tcp",
                                    "params": {"address_base": "1-basiert", "template": dt.PREFIX + "Mein WR"}})
    items = client.post(f"/api/connections/{cid2}/browse").json()["items"]
    assert items[0]["params"]["address"] == 40084 and items[0]["unit"] == "W"
    assert client.get(f"/api/connections/{cid2}/device-templates/{tid}/items").json()["items"] == items

    assert client.put(f"/api/device-templates/{tid}", json={"name": "Mein WR (2)"}).status_code == 400
    assert client.delete(f"/api/device-templates/{tid}").status_code == 200
    assert len(client.get("/api/device-templates").json()["items"]) == 1
    assert client.get("/api/device-templates/builtin/export", params={"name": next(iter(mt.TEMPLATES))}).status_code == 200
    client.cookies.set("dc_session", client.viewer)
    assert client.get("/api/device-templates").status_code == 403
    assert client.post("/api/device-templates/import", content=json.dumps(data)).status_code == 403
