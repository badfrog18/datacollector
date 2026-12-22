"""Einheit je Variable: Prüfung, Erkennung, Migration, API und Schreibziele."""
import json
import os
import sqlite3
import tempfile

import pytest

os.environ.setdefault("COLLECTOR_DB", os.path.join(tempfile.mkdtemp(), "collector.db"))

from app.web import guard  # noqa: E402
from app import units  # noqa: E402


@pytest.mark.parametrize("label, unit", [
    ("AC-Leistung gesamt [W]", "W"),
    ("Innentemperatur [°C]", "°C"),
    ("Volumen [m3]", "m³"),
    ("Ladeleistung (kW)", "kW"),
    ("9.004 Helligkeit (Lux)", "lx"),
    ("Zustand (307 = Ok, 455 = Warnung)", ""),
    ("Leistungsfaktor", ""),
    ("", ""),
    ("Text [<b>]", ""),
])
def test_from_label(label, unit):
    assert units.from_label(label) == unit


def test_clean():
    assert units.clean("  kWh ") == "kWh"
    assert units.clean("") == ""
    for bad in ("<script>", "a\"b", "x" * 17, "W\x01h", "[W]"):
        with pytest.raises(ValueError):
            units.clean(bad)
    assert units.safe("<b>") == ""


def test_fill_prefers_plugin_unit_and_meter():
    items = units.fill([
        {"name": "a", "label": "Leistung [W]"},
        {"name": "b", "label": "Leistung [W]", "unit": "kW"},
        {"name": "c", "label": "1.8.0", "meter": {"kind": "strom_bezug", "unit": "kWh"}},
        {"name": "d", "label": "Status"},
        {"name": "e", "label": "x", "unit": "<b>"},
    ])
    assert [i.get("unit") for i in items] == ["W", "kW", "kWh", None, None]


def test_knx_dpt_unit():
    from app.plugins.knx import dpt_unit
    assert dpt_unit("9.001 Temperatur (°C)") == "°C"
    assert dpt_unit("5.001 Prozent (0-100 %)") == "%"
    assert dpt_unit("14.076 Volumen (m³)") == "m³"
    assert dpt_unit("1.001 Schalten (Ein/Aus)") == ""
    assert dpt_unit("auto") == ""


def test_migration_uebernimmt_zaehler_einheit(tmp_path, monkeypatch):
    from app import store
    path = tmp_path / "alt.db"
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE connections (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, type TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 0, interval_s REAL NOT NULL DEFAULT 5, measurement TEXT NOT NULL DEFAULT '',
            tags TEXT NOT NULL DEFAULT '{}', params TEXT NOT NULL DEFAULT '{}');
        CREATE TABLE variables (id INTEGER PRIMARY KEY, connection_id INTEGER NOT NULL, name TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1, measurement TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '{}',
            scale REAL NOT NULL DEFAULT 1, offset REAL NOT NULL DEFAULT 0, params TEXT NOT NULL DEFAULT '{}',
            meter TEXT NOT NULL DEFAULT '{}');
        INSERT INTO connections(id, name, type) VALUES (1, 'Zähler', 'simulator');
    """)
    c.execute("INSERT INTO variables(id, connection_id, name, meter) VALUES (1, 1, 'bezug', ?)",
              (json.dumps({"kind": "strom_bezug", "unit": "kWh"}),))
    c.execute("INSERT INTO variables(id, connection_id, name) VALUES (2, 1, 'leistung')")
    c.commit()
    c.close()
    monkeypatch.setattr(store, "DB_PATH", str(path))
    store.reopen()
    try:
        assert store.get_variable(1)["unit"] == "kWh"
        assert store.get_variable(2)["unit"] == ""
    finally:
        monkeypatch.undo()
        store.reopen()


@pytest.fixture()
def client(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main, store
    for c in store.list_connections():
        store.delete_connection(c["id"])
    monkeypatch.setattr(main.manager, "restart_if_running", lambda cid: None)
    monkeypatch.setattr(guard, "current_user", lambda request: {"id": 1, "username": "t", "role": "admin"})
    monkeypatch.setattr(main.auth, "audit", lambda *a, **k: None)
    cl = TestClient(main.app, headers={"X-DC": "1"})
    cid = store.create_connection({"name": "Sim", "type": "simulator", "params": {}})
    return cl, cid


def test_api_einheit_und_zaehler_gleich(client):
    from app import store
    cl, cid = client
    r = cl.post(f"/api/connections/{cid}/variables",
                json={"name": "e", "params": {"signal": "zaehler"}, "unit": "kWh",
                      "meter": {"kind": "strom_bezug", "unit": "Wh"}})
    assert r.status_code == 200, r.text
    v = store.get_variable(r.json()["id"])
    assert v["unit"] == "kWh" and v["meter"]["unit"] == "kWh"
    # ältere Skripte: nur Zähler-Einheit
    r = cl.post(f"/api/connections/{cid}/variables",
                json={"name": "alt", "params": {}, "meter": {"kind": "gas", "unit": "m³"}})
    assert store.get_variable(r.json()["id"])["unit"] == "m³"
    # Ändern ohne „unit“ lässt die Einheit stehen
    vid = r.json()["id"]
    cl.put(f"/api/variables/{vid}", json={"name": "alt", "params": {}})
    assert store.get_variable(vid)["unit"] == "m³"
    # Einheit ändern zieht die Zähler-Einheit mit
    cl.put(f"/api/variables/{vid}", json={"name": "alt", "params": {}, "unit": "kWh"})
    v = store.get_variable(vid)
    assert v["unit"] == "kWh" and v["meter"]["unit"] == "kWh"
    # unzulässige Zeichen
    r = cl.post(f"/api/connections/{cid}/variables", json={"name": "x", "params": {}, "unit": "<b>"})
    assert r.status_code == 422


def test_bulk_und_csv(client):
    from app import store
    cl, cid = client
    a = store.create_variable(cid, {"name": "a", "params": {}})
    b = store.create_variable(cid, {"name": "b", "params": {}, "meter": {"kind": "wasser", "unit": "l"}, "unit": "l"})
    r = cl.post(f"/api/connections/{cid}/variables/bulk-update", json={"ids": [a, b], "set": {"unit": "m³"}})
    assert r.status_code == 200, r.text
    assert store.get_variable(a)["unit"] == "m³" and store.get_variable(b)["meter"]["unit"] == "m³"
    assert cl.post(f"/api/connections/{cid}/variables/bulk-update",
                   json={"ids": [a], "set": {"unit": "<x>"}}).status_code == 400
    csv_text = cl.get(f"/api/connections/{cid}/variables.csv").text
    head = csv_text.lstrip("﻿").splitlines()[0].split(";")
    assert "einheit" in head
    # Import ohne Spalte einheit lässt die Einheit stehen, mit Spalte setzt er sie
    cl.post(f"/api/connections/{cid}/variables.csv", content="name;scale\na;2\n")
    assert store.get_variable(a)["unit"] == "m³"
    cl.post(f"/api/connections/{cid}/variables.csv", content="name;einheit\na;W\n")
    assert store.get_variable(a)["unit"] == "W"


def test_export_import_alt(client):
    from app import store
    cl, cid = client
    data = {"version": 2, "targets": [], "connections": [{
        "name": "Alt", "type": "simulator", "params": {},
        "variables": [{"name": "z", "params": {}, "meter": {"kind": "gas", "unit": "m³"}},
                      {"name": "y", "params": {}, "unit": "<bad>"}]}]}
    store.import_all(data)
    c = next(x for x in store.list_connections() if x["name"] == "Alt")
    got = {v["name"]: v["unit"] for v in store.list_variables(c["id"])}
    assert got == {"z": "m³", "y": ""}
    exp = store.export_all()
    assert any(v.get("unit") == "m³" for cc in exp["connections"] for v in cc["variables"])


def test_alarm_text_mit_einheit():
    from app import alarms
    rule = alarms.clean_rule({"name": "PV", "vid": 1, "op": "<", "limit": 50, "hyst": 10})
    assert alarms.describe(rule, "W") == "< 50 W (Hysterese 10 W)"
    _, body = alarms.message("come", rule, 12.5, "PAC (Fronius)", "host", unit="W")
    assert "PAC (Fronius) = 12.5 W" in body and "< 50 W" in body
    assert alarms.describe(rule) == "< 50 (Hysterese 10)"


def test_influx_unit_tag(monkeypatch):
    from app.targets import InfluxTarget
    rec = [{"measurement": "pv", "tags": {"connection": "PV"}, "fields": {"pac": 1.0}, "ts_ms": 1, "unit": "W"}]
    sent = []

    class FakeApi:
        def write(self, bucket, org, record, write_precision):
            sent.extend(p.to_line_protocol() for p in record)

    class FakeClient:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def write_api(self, write_options=None): return FakeApi()

    for on, expect in ((False, "pv,connection=PV pac=1 1"), (True, "pv,connection=PV,unit=W pac=1 1")):
        sent.clear()
        t = InfluxTarget({"url": "http://x", "bucket": "b", "unit_tag": on})
        monkeypatch.setattr(t, "_client", lambda: FakeClient())
        t.write(rec)
        assert sent == [expect]


def test_sql_rows_mit_einheit():
    from app.targets import PostgresTarget
    t = PostgresTarget({"host": "x", "database": "d", "user": "u"})
    rows = t._rows([{"measurement": "pv", "tags": {"connection": "PV"}, "fields": {"pac": 1.0}, "ts_ms": 0, "unit": "W"},
                    {"measurement": "pv", "tags": {"connection": "PV"}, "fields": {"st": "ok"}, "ts_ms": 0}])
    assert [r[7] for r in rows["messwerte"]] == ["W", None]
    assert "einheit" in t._create_sql("messwerte")[0]
