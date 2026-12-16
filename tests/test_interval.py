"""Abfrageintervall je Variable: Speichern/Migration, Planung im Collector, API, CSV, Gerätevorlagen."""
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import auth, collector, devtemplates, store  # noqa: E402


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    store.db()
    yield tmp_path
    if store._db is not None:
        store._db.close()
    store._db = None


def _conn(interval=5):
    return store.create_connection({"name": "SPS", "type": "simulator", "enabled": False, "interval_s": interval,
                                    "measurement": "", "tags": {}, "params": {}})


def test_migration_adds_column_with_default(tmp_path, monkeypatch):
    path = tmp_path / "alt.db"
    c = sqlite3.connect(path)   # Stand v0.27: Tabelle ohne interval_s
    c.executescript(store.SCHEMA.replace("    interval_s REAL NOT NULL DEFAULT 0,\n    UNIQUE", "    UNIQUE"))
    assert "interval_s" not in [r[1] for r in c.execute("PRAGMA table_info(variables)")]
    c.execute("INSERT INTO connections(name,type) VALUES('A','simulator')")
    c.execute("INSERT INTO variables(connection_id,name) VALUES(1,'x')")
    c.commit()
    c.close()
    monkeypatch.setattr(store, "DB_PATH", str(path))
    monkeypatch.setattr(store, "_db", None)
    try:
        assert store.list_variables(1)[0]["interval_s"] == 0
    finally:
        store._db.close()
        store._db = None


def test_store_cleans_interval(db):
    cid = _conn()
    vals = {"a": 60, "b": 0, "c": -3, "d": 0.01, "e": "x", "f": 10 ** 9, "g": float("nan")}
    for name, iv in vals.items():
        store.create_variable(cid, {"name": name, "params": {}, "interval_s": iv})
    got = {v["name"]: v["interval_s"] for v in store.list_variables(cid)}
    assert got == {"a": 60, "b": 0, "c": 0, "d": 0.1, "e": 0, "f": store.MAX_INTERVAL_S, "g": 0}


def test_var_interval_inherits():
    conn = {"interval_s": 5}
    assert collector.var_interval(conn, {"interval_s": 0}) == 5
    assert collector.var_interval(conn, {}) == 5
    assert collector.var_interval(conn, {"interval_s": 60}) == 60
    assert collector.var_interval({"interval_s": 0}, {}) == 5   # wie bisher: 0/leer -> 5 s


def test_schedule_only_due_variables():
    conn = {"interval_s": 5}
    vs = [{"id": 1, "interval_s": 0}, {"id": 2, "interval_s": 1}, {"id": 3, "interval_s": 60}]
    due = {}
    seen = []
    t = 1000.0
    while t < 1121:   # 2 Minuten simulieren, Sprung immer zur nächsten Fälligkeit
        d = collector.due_variables(due, vs, t)
        if d:
            seen += [(round(t, 3), v["id"]) for v in d]
            collector.schedule(due, d, conn, t)
        t = min(due.values())
    cnt = {i: sum(1 for _, x in seen if x == i) for i in (1, 2, 3)}
    assert cnt == {1: 25, 2: 121, 3: 3}         # 0..120 s: alle 5 s / jede Sekunde / bei 0, 60, 120
    # gleiche Fälligkeit -> gemeinsam gelesen (ein read()-Aufruf), kein Driften durch Gleitkomma
    assert (1060.0, 3) in seen and (1060.0, 1) in seen and (1060.0, 2) in seen


def test_schedule_after_delay_does_not_catch_up():
    conn = {"interval_s": 5}
    v = [{"id": 1}]
    due = {}
    collector.schedule(due, v, conn, 0.0)
    assert due[1] == 5.0
    collector.schedule(due, v, conn, 5.0)        # pünktlich -> festes Raster
    assert due[1] == 10.0
    collector.schedule(due, v, conn, 31.0)       # Gerät hing 21 s: nicht 4x nachholen
    assert due[1] == 36.0


def test_due_drops_removed_and_new_is_due():
    due = {1: 50.0, 9: 10.0}
    d = collector.due_variables(due, [{"id": 1}, {"id": 2}], 20.0)
    assert [v["id"] for v in d] == [2] and 9 not in due


def test_next_wait(monkeypatch):
    monkeypatch.setattr(collector.time, "monotonic", lambda: 100.0)
    assert collector.next_wait({}, 5) == 5
    assert collector.next_wait({1: 101.5, 2: 160.0}, 5) == 1.5
    assert collector.next_wait({1: 3600.0}, 5) == 5        # höchstens ein Verbindungsintervall
    assert collector.next_wait({1: 99.0}, 5) == 0


class FakePlugin:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def read(self, variables):
        self.calls.append(sorted(v["name"] for v in variables))
        if self.fail:
            return {v["id"]: ConnectionError("weg") for v in variables}
        return {v["id"]: 1.0 for v in variables}


def test_worker_cycle_passes_only_due(db, monkeypatch):
    cid = _conn(5)
    store.create_variable(cid, {"name": "schnell", "params": {}})
    store.create_variable(cid, {"name": "langsam", "params": {}, "interval_s": 3600})
    sent = []
    monkeypatch.setattr(collector.targets, "dispatch", lambda tg, recs: sent.extend(recs))
    w = collector.Worker(store.get_connection(cid))
    w.plugin = FakePlugin()
    clock = [1000.0]
    monkeypatch.setattr(collector.time, "monotonic", lambda: clock[0])
    assert w._cycle() is None
    assert w.plugin.calls == [["langsam", "schnell"]]
    clock[0] = 1002.0
    assert w._cycle() is False                       # nichts fällig -> kein read()
    clock[0] = 1005.0
    w._cycle()
    assert w.plugin.calls[-1] == ["schnell"]
    assert [list(r["fields"]) for r in sent] == [["langsam"], ["schnell"], ["schnell"]]
    assert w.state["error"] is None and w.state["cycles"] == 2


def test_worker_connection_error_rereads_slow_variable(db, monkeypatch):
    cid = _conn(5)
    store.create_variable(cid, {"name": "langsam", "params": {}, "interval_s": 3600})
    monkeypatch.setattr(collector.targets, "dispatch", lambda tg, recs: None)
    w = collector.Worker(store.get_connection(cid))
    w.plugin = FakePlugin(fail=True)
    monkeypatch.setattr(collector.time, "monotonic", lambda: 1000.0)
    with pytest.raises(RuntimeError):
        w._cycle()
    assert w.due == {}                                # nach Neuverbindung sofort wieder fällig, nicht erst in 1 h


@pytest.fixture()
def client(db):
    from fastapi.testclient import TestClient
    from app import main
    uid = auth.create_user({"username": "ed", "pw_hash": "", "role": "bearbeiter"})
    return TestClient(main.app, cookies={"dc_session": auth.new_session(uid)}, headers={"X-DC": "1"})


def test_api_create_update_bulk_csv(client):
    cid = _conn(5)
    r = client.post(f"/api/connections/{cid}/variables", json={"name": "a", "params": {}, "interval_s": 60})
    assert r.status_code == 200, r.text
    vid = store.list_variables(cid)[0]["id"]
    assert store.get_variable(vid)["interval_s"] == 60
    # ältere Oberfläche ohne interval_s: bleibt erhalten
    assert client.put(f"/api/variables/{vid}", json={"name": "a", "params": {}, "scale": 2}).status_code == 200
    assert store.get_variable(vid)["interval_s"] == 60
    assert client.post(f"/api/connections/{cid}/variables", json={"name": "b", "params": {}, "interval_s": -1}).status_code == 422
    # Massenänderung
    vid2 = store.create_variable(cid, {"name": "b", "params": {}})
    r = client.post(f"/api/connections/{cid}/variables/bulk-update", json={"ids": [vid, vid2], "set": {"interval_s": 3600}})
    assert r.status_code == 200 and {v["interval_s"] for v in store.list_variables(cid)} == {3600}
    r = client.post(f"/api/connections/{cid}/variables/bulk-update", json={"ids": [vid], "set": {"interval_s": 0}})
    assert store.get_variable(vid)["interval_s"] == 0 and store.get_variable(vid2)["interval_s"] == 3600
    assert client.post(f"/api/connections/{cid}/variables/bulk-update",
                       json={"ids": [vid], "set": {"interval_s": 10 ** 7}}).status_code == 400
    assert client.post(f"/api/connections/{cid}/variables/bulk-update",
                       json={"ids": [vid], "set": {"interval_s": ""}}).status_code == 200
    assert store.get_variable(vid2)["interval_s"] == 3600
    # CSV hin und zurück
    csv_text = client.get(f"/api/connections/{cid}/variables.csv").text
    assert csv_text.splitlines()[0].split(";")[10] == "intervall_s"
    store.update_variable(vid2, {"interval_s": 0})
    r = client.post(f"/api/connections/{cid}/variables.csv", content=csv_text.encode(), headers={"Content-Type": "text/csv"})
    assert r.status_code == 200 and r.json()["errors"] == []
    assert store.get_variable(vid2)["interval_s"] == 3600
    # alte CSV ohne Spalte: Intervall bleibt
    r = client.post(f"/api/connections/{cid}/variables.csv", content="name;scale\nb;1\n".encode(),
                    headers={"Content-Type": "text/csv"})
    assert r.status_code == 200 and store.get_variable(vid2)["interval_s"] == 3600
    r = client.post(f"/api/connections/{cid}/variables.csv", content="name;intervall_s\nb;-5\n".encode(),
                    headers={"Content-Type": "text/csv"})
    assert r.json()["errors"] and store.get_variable(vid2)["interval_s"] == 3600


def test_export_import_keeps_interval(db):
    cid = _conn()
    store.create_variable(cid, {"name": "z", "params": {}, "interval_s": 900})
    data = store.export_all()
    store.import_all(data, replace=True)
    assert store.list_variables(store.list_connections()[0]["id"])[0]["interval_s"] == 900


def test_template_interval():
    base = {"format": devtemplates.FORMAT, "version": devtemplates.VERSION, "type": "modbus_tcp", "name": "T"}
    p = {"register_type": "Input Register (FC4)", "address": 12, "datatype": "FLOAT32"}
    tpl, _ = devtemplates.validate({**base, "variables": [{"name": "a", "params": p, "interval_s": 3600},
                                                          {"name": "b", "params": p}]})
    assert tpl["variables"][0]["interval_s"] == 3600 and "interval_s" not in tpl["variables"][1]
    with pytest.raises(devtemplates.TemplateError):
        devtemplates.validate({**base, "variables": [{"name": "a", "params": p, "interval_s": -1}]})
    with pytest.raises(devtemplates.TemplateError):
        devtemplates.validate({**base, "variables": [{"name": "a", "params": p, "interval_s": "x"}]})
