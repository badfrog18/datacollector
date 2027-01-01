"""Verbindungsstatus als eigene Variable: 1 = gelesen, 0 = Lesen nicht möglich, immer geschrieben."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import collector, condition, devtemplates, store  # noqa: E402
from app.plugins import REGISTRY, load_plugins  # noqa: E402
from app.plugins.base import ConnectionPlugin  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")


class Fake(ConnectionPlugin):
    """Gerät, das auf Befehl ausfällt."""
    type_id = "fake_status"
    label = "Fake"
    connect_error = None
    read_fn = staticmethod(lambda vs: {v["id"]: 21.5 for v in vs})

    def connect(self):
        if Fake.connect_error:
            raise ConnectionError(Fake.connect_error)

    def disconnect(self):
        pass

    def read(self, variables):
        return Fake.read_fn(variables)


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    load_plugins()
    monkeypatch.setitem(REGISTRY, "fake_status", Fake)
    monkeypatch.setattr(Fake, "connect_error", None)
    monkeypatch.setattr(Fake, "read_fn", staticmethod(lambda vs: {v["id"]: 21.5 for v in vs}))
    store.db()
    yield tmp_path
    if store._db is not None:
        store._db.close()
    store._db = None


@pytest.fixture()
def out(monkeypatch):
    """Alles, was an die Datenbanken ginge: [(Name, Wert, Zeit in s)]"""
    got = []
    monkeypatch.setattr(collector.targets, "dispatch", lambda ids, recs: got.extend(
        (n, x, r["ts_ms"] / 1000) for r in recs for n, x in r["fields"].items()))
    return got


def _conn(interval=5, status=True, write=None, **kw):
    cid = store.create_connection({"name": "SPS", "type": "fake_status", "interval_s": interval, "write": write or {}, **kw})
    store.create_variable(cid, {"name": "Druck", "params": {}})
    if status:
        store.set_record_status(cid, True)
    return cid


def _worker(cid, connected=True):
    w = collector.Worker(store.get_connection(cid))
    if connected:
        w.plugin = Fake({})
    return w


def _status(out):
    return [(x, ts) for n, x, ts in out if n == store.STATUS_NAME]


def test_off_by_default_nothing_changes(db, out):
    w = _worker(_conn(status=False))
    w._cycle()
    w._status_down(time.time())
    assert [(n, x) for n, x, _ in out] == [("Druck", 21.5)]


def test_one_with_same_time_as_values(db, out):
    w = _worker(_conn())
    w._cycle()
    assert [(n, x) for n, x, _ in out] == [("Druck", 21.5), (store.STATUS_NAME, 1.0)]
    assert out[0][2] == out[1][2]


def test_status_variable_is_not_read_from_device(db, out, monkeypatch):
    seen = []
    monkeypatch.setattr(Fake, "read_fn", staticmethod(lambda vs: seen.extend(v["name"] for v in vs) or {}))
    _worker(_conn())._cycle()
    assert seen == ["Druck"]
    r = collector.test_connection(store.get_connection(1), store.list_variables(1))
    assert len(r["values"]) == 1


def test_ignores_on_change_and_condition(db, out):
    w = _worker(_conn(write={"mode": "aenderung", "heartbeat_s": 0, "condition": "Druck > 100"}))
    for _ in range(3):
        w.due.clear()
        w._status = None   # Mindestabstand von 1 s überspringen
        w._cycle()
    assert [x for x, _ in _status(out)] == [1.0] * 3
    assert not [n for n, _, _ in out if n == "Druck"]


def test_at_most_one_per_second(db, out):
    w = _worker(_conn(interval=0.1))
    for _ in range(3):
        w.due.clear()
        w._cycle()
    assert len(_status(out)) == 1


def test_zero_when_no_variable_delivers(db, out, monkeypatch):
    cid = _conn()
    store.create_variable(cid, {"name": "Temp", "params": {}})
    w = _worker(cid)
    monkeypatch.setattr(Fake, "read_fn", staticmethod(
        lambda vs: {v["id"]: ValueError("Adresse") if v["name"] == "Druck" else 1 for v in vs}))
    w._cycle()
    assert _status(out)[-1][0] == 1.0   # eine falsche Adresse ist kein Ausfall
    monkeypatch.setattr(Fake, "read_fn", staticmethod(lambda vs: {v["id"]: ValueError("x") for v in vs}))
    w.due.clear()
    w._cycle()
    assert _status(out)[-1][0] == 0.0


def test_lost_connection_leaves_status_to_run(db, out, monkeypatch):
    w = _worker(_conn())
    monkeypatch.setattr(Fake, "read_fn", staticmethod(lambda vs: {v["id"]: ConnectionError("weg") for v in vs}))
    with pytest.raises(RuntimeError):
        w._cycle()
    assert out == []


def test_backfill_after_long_timeout(db, out):
    """Erst nach 22 s Timeout gescheitert: Nullen ab Beginn des Versuchs, im Takt der Verbindung."""
    w = _worker(_conn(interval=5))
    now = time.time()
    w._status = (1, now - 27)
    w._status_down(now - 22)
    got = _status(out)
    assert [x for x, _ in got] == [0.0] * 5
    assert [round(now - ts) for _, ts in got] == [22, 17, 12, 7, 2]
    w._status_down(now)   # nächster Versuch gleich danach: nichts doppelt
    assert len(_status(out)) == 5


def test_backfill_is_limited_and_survives_clock_change(db, out):
    w = _worker(_conn(interval=1))
    w._status_down(time.time() - 10 ** 6)
    assert len(out) <= collector.STATUS_MAX_FILL + 1
    out.clear()
    w._status = (0, time.time() + 3600)   # Uhr zurückgestellt
    w._status_down(time.time())
    assert len(out) == 1


def test_nothing_after_stop(db, out):
    w = _worker(_conn())
    w.stop()
    w._status_down(time.time() - 30)
    assert out == []


@pytest.fixture()
def mgr(monkeypatch):
    """Eigener Manager mit laufendem Wächter."""
    m = collector.Manager()
    monkeypatch.setattr(collector, "manager", m)
    monkeypatch.setattr(collector, "WATCH_S", 0.1)
    monkeypatch.setattr(collector.targets, "workers", {})
    yield m
    ws = list(m.workers.values())
    m.stop_all()
    for w in ws:
        w.thread.join(5)


def _wait(cond, s=10):
    end = time.time() + s
    while time.time() < end and not cond():
        time.sleep(0.05)
    assert cond()


def _check_outage(out):
    """Erst Einsen, dann Nullen, dann wieder Einsen, ohne Lücke und in der richtigen Reihenfolge."""
    got = _status(out)
    vals = [x for x, _ in got]
    a, b = vals.index(0.0), len(vals) - vals[::-1].index(0.0)
    assert a > 0 and vals[b:] and set(vals[a:b]) == {0.0}
    assert max(y[1] - x[1] for x, y in zip(got, got[1:])) < 1.6
    assert [ts for _, ts in got] == sorted(ts for _, ts in got)
    return b - a


def test_outage_and_recovery_in_real_worker(db, out, mgr, monkeypatch):
    """Ganzer Ablauf: lesen, Ausfall, Warten auf das Neuverbinden, wieder da."""
    cid = _conn(interval=1, enabled=True)
    mgr.start_all()
    time.sleep(1.5)
    monkeypatch.setattr(Fake, "connect_error", "aus")
    monkeypatch.setattr(Fake, "read_fn", staticmethod(lambda vs: (_ for _ in ()).throw(ConnectionError("weg"))))
    time.sleep(5)
    monkeypatch.setattr(Fake, "read_fn", staticmethod(lambda vs: {v["id"]: 21.5 for v in vs}))
    monkeypatch.setattr(Fake, "connect_error", None)
    _wait(lambda: _status(out)[-1][0] == 1.0)
    mgr.stop(cid)
    assert _check_outage(out) >= 5


def test_hanging_read_is_reported_at_once(db, out, mgr, monkeypatch):
    """Das Gerät antwortet erst nach 4 s, das Lesen gelingt am Ende: trotzdem sofort Fehler und Status 0."""
    monkeypatch.setattr(collector, "HANG_S", 1.0)
    cid = _conn(interval=1, enabled=True)
    mgr.start_all()
    time.sleep(1.5)
    w = mgr.workers[cid]
    ev = threading.Event()
    monkeypatch.setattr(Fake, "read_fn", staticmethod(lambda vs: ev.wait(10) and {v["id"]: 21.5 for v in vs}))
    t0 = time.time()
    _wait(lambda: w.state["state"] == "fehler", 4)
    assert time.time() - t0 < 3 and "hängt" in w.state["error"] and _status(out)[-1][0] == 0.0
    time.sleep(2)
    ev.set()
    _wait(lambda: w.state["state"] == "verbunden" and _status(out)[-1][0] == 1.0)
    assert w.state["error"] is None
    mgr.stop(cid)
    assert _check_outage(out) >= 3


def test_slow_devices_are_not_reported(db):
    w = _worker(_conn())
    assert w._hang_limit() == collector.HANG_FIRST_S   # erster Lesevorgang, z. B. Symboltabelle laden
    w._first_read = False
    w.hist["read_ms"].extend([40, 50, 30000])          # ein einzelner Hänger zählt nicht
    assert w._hang_limit() == collector.HANG_S
    w.hist["read_ms"].extend([4000] * 10)
    assert w._hang_limit() == 12
    w.plugin.loading = True
    assert w._hang_limit() == collector.HANG_LOADING_S


def test_hanging_database_is_reported(db, monkeypatch):
    from app import targets as tm
    ev, busy = threading.Event(), threading.Event()

    class Slow:
        batch = 100

        def __init__(self, params):
            pass

        def write(self, recs):
            busy.set()
            ev.wait(10)

        def take_rejected(self):
            return 0, ""

        def close(self):
            pass
    notes = []
    monkeypatch.setitem(tm.TARGET_TYPES, "slow", Slow)
    monkeypatch.setattr(tm.eventlog.LOG, "problem", lambda *a, **k: notes.append(a[3]))
    monkeypatch.setattr(tm, "buffer_dir", lambda: str(db))
    w = tm.TargetWorker({"id": 77, "name": "DB", "type": "slow", "params": {}})
    try:
        w.add([{"measurement": "m", "tags": {}, "fields": {"a": 1.0}, "ts_ms": 1}])
        assert busy.wait(5)
        w.watch()
        assert w.status["ok"] is None and not notes      # kurze Verzögerung: keine Meldung
        monkeypatch.setattr(tm, "WRITE_HANG_S", 0.0)
        time.sleep(0.05)
        w.watch()
        w.watch()
        assert w.status["ok"] is False and len(notes) == 1 and "hängt" in notes[0]
        ev.set()
        _wait(lambda: w.status["ok"] is True, 5)
        assert w.status["last_error"] is None and w.snapshot()["buffered"] == 0
    finally:
        ev.set()
        w.stop()
        w.thread.join(5)


def test_live_value_usable_in_conditions(db, out):
    cid = _conn()
    w = _worker(cid)
    w._cycle()
    vs = store.list_variables(cid)
    assert condition.Evaluator().check(f"{store.STATUS_NAME} == 1", cid, vs, w.values, {})[0] is True
    sid = next(v["id"] for v in vs if store.is_status(v))
    w.values[sid]["ts"] = 0
    assert w._cycle() is False            # nichts fällig: der Status gilt weiter, wird aber nicht neu geschrieben
    assert w.values[sid]["ts"] > 0 and len(_status(out)) == 1


# ---------- Speichern, Export, Vorlagen ----------
def test_switch_keeps_variable(db):
    cid = _conn()
    sid = next(v["id"] for v in store.list_variables(cid) if store.is_status(v))
    store.set_record_status(cid, False)
    assert not store.records_status(cid) and store.get_variable(sid)["enabled"] is False
    store.set_record_status(cid, True)
    store.set_record_status(cid, True)
    assert store.records_status(cid)
    assert [v["id"] for v in store.list_variables(cid) if store.is_status(v)] == [sid]


def test_down_does_not_copy_all_variables(db, out, monkeypatch):
    """Der Wächter läuft jede Sekunde über alle ausgefallenen Verbindungen und darf dabei nicht alle Variablen laden."""
    cid = _conn()
    w = _worker(cid)
    monkeypatch.setattr(store, "list_variables", lambda *a, **k: pytest.fail("alle Variablen geladen"))
    w._status_down(time.time())
    assert [x for x, _ in _status(out)] == [0.0]
    store.update_variable(store.status_variables(cid)[0]["id"], {"enabled": False})   # Zwischenspeicher fällt
    assert store.status_variables(cid) == [] and not store.records_status(cid)


def test_name_already_taken(db):
    cid = _conn(status=False)
    store.create_variable(cid, {"name": store.STATUS_NAME, "params": {}})
    store.set_record_status(cid, True)
    assert [v["name"] for v in store.list_variables(cid) if store.is_status(v)] == [store.STATUS_NAME + "_2"]


def test_export_import_keeps_status(db):
    _conn()
    data = json.loads(json.dumps(store.export_all()))
    data["connections"][0]["variables"][0]["kind"] = "quatsch"   # fremde Werte fallen weg
    store.import_all(data, replace=True)
    cid = store.list_connections()[0]["id"]
    assert store.records_status(cid)
    assert {v["name"]: v["kind"] for v in store.list_variables(cid)} == {"Druck": "", store.STATUS_NAME: "status"}


# ---------- REST-API ----------
@pytest.fixture()
def client(db, monkeypatch):
    from fastapi.testclient import TestClient

    from app import auth, main
    uid = auth.create_user({"username": "ed", "pw_hash": "", "role": "bearbeiter"})
    monkeypatch.setattr(collector.manager, "start", lambda cid: None)
    return TestClient(main.app, cookies={"dc_session": auth.new_session(uid)}, headers={"X-DC": "1"})


def test_api_connection_option(client):
    body = {"name": "A", "type": "simulator"}
    cid = client.post("/api/connections", json=body).json()["id"]
    get = lambda: client.get("/api/connections").json()[0]  # noqa: E731
    assert get()["record_status"] is False and get()["variables"] == []
    assert client.put(f"/api/connections/{cid}", json={**body, "record_status": True}).status_code == 200
    assert get()["record_status"] is True
    client.put(f"/api/connections/{cid}", json=body)   # ältere Skripte schicken das Feld nicht
    assert get()["record_status"] is True
    r = client.post("/api/connections/bulk-update", json={"ids": [cid], "set": {"record_status": False}})
    assert r.status_code == 200 and get()["record_status"] is False
    r = client.post("/api/connections/bulk-update", json={"ids": [cid], "set": {"record_status": "ja"}})
    assert r.status_code == 400
    v1 = client.get("/api/v1/connections").json()[0]
    assert v1["record_status"] is False and v1["variables"] == 1
    assert client.get("/api/v1/variables").json()[0]["connection_status"] is True


def test_api_status_variable_edit_csv_template(client):
    cid = client.post("/api/connections", json={"name": "M", "type": "modbus_tcp", "params": {"host": "127.0.0.1"},
                                                "record_status": True}).json()["id"]
    v = client.get("/api/connections").json()[0]["variables"][0]
    r = client.put(f"/api/variables/{v['id']}", json={**v, "name": "SPS_da", "scale": 5, "params": {"address": 1}})
    assert r.status_code == 200
    got = store.get_variable(v["id"])
    assert (got["name"], got["scale"], got["params"], got["kind"]) == ("SPS_da", 1, {}, "status")
    r = client.post(f"/api/connections/{cid}/variables/bulk-update",
                    json={"ids": [v["id"]], "set": {"scale": 3, "params": {"datatype": "INT16"}, "unit": "x"}})
    assert r.status_code == 200
    got = store.get_variable(v["id"])
    assert (got["scale"], got["params"], got["unit"]) == (1, {}, "x")
    assert "SPS_da" not in client.get(f"/api/connections/{cid}/variables.csv").text
    # nur der Status vorhanden: nichts für eine Vorlage
    assert client.post(f"/api/connections/{cid}/device-template", json={"name": "V"}).status_code == 400
    store.create_variable(cid, {"name": "P", "params": {"address": 1, "datatype": "INT16"}})
    assert client.post(f"/api/connections/{cid}/device-template", json={"name": "V"}).json()["count"] == 1
    assert devtemplates.by_name("V")["variables"][0]["name"] == "P"


def test_history_series_has_gap(client):
    cid = client.post("/api/connections", json={"name": "A", "type": "simulator", "interval_s": 10, "record_status": True}).json()["id"]
    for name, kw in (("normal", {}), ("langsam", {"interval_s": 600}), ("aend", {"write": {"mode": "aenderung", "heartbeat_s": 900}}),
                     ("nie", {"write": {"mode": "aenderung", "heartbeat_s": 0}}), ("bed", {"write": {"condition": "normal > 1"}})):
        store.create_variable(cid, {"name": name, "params": {}, **kw})
    vs = client.get("/api/history/series").json()["connections"][0]["variables"]
    assert {v["name"]: v["gap_s"] for v in vs} == {"normal": 30, "langsam": 1800, "aend": 1800, "nie": None, "bed": None,
                                                 store.STATUS_NAME: 30}


def test_no_gap_for_sources_that_only_send(db):
    c = {"id": 1, "type": "mqtt", "interval_s": 5, "params": {"mode": "nur neue Nachrichten"}}
    assert collector.gap_s(c, {"id": 1}) is None
    assert collector.gap_s({**c, "params": {}}, {"id": 1}) == 15


@pytest.mark.skipif(not shutil.which("node"), reason="node fehlt")
def test_chart_gaps():
    """Lücken nur dort unterbrechen, wo wirklich Werte fehlen."""
    js = """
      global.window = {}; global.localStorage = {getItem: () => null};
      require(process.argv[1]);
      const now = Date.now(), T = now - 3600e3, s = (...x) => x.map(t => [T + t * 1000, 1]);
      const day = 86400e3, old = [[now - 40 * day, 1], [now - 40 * day + 3600e3, 1]];
      const broken = (pts, o) => window.DCChart.align(["a"], {a: pts}, 60, o)[1].includes(null);
      const auto = (pts, o) => window.DCChart.align(["a"], {a: pts}, undefined, o)[1].includes(null);   // Vorgabe
      console.log(JSON.stringify([
        broken(s(0, 5, 10, 90), {gaps: {a: 15}}),          // 80 s ohne Wert bei 5 s Takt
        broken(s(0, 5, 50), {gaps: {a: 15}}),              // unter 1 min
        broken(s(0, 600, 1200), {gaps: {a: 1800}}),        // alle 10 min abgefragt
        broken(s(0, 300), {gaps: {a: null}}),              // ohne festen Takt
        broken(s(0, 1000), {gaps: {a: null}}),             // wie bisher ab 15 min
        broken(s(0, 120, 240), {gaps: {a: 15}, bucket: 120}),
        broken(old, {gaps: {a: 15}, steps: [[30 * 86400, 3600]]}),
        broken(old, {gaps: {a: 15}, steps: [[50 * 86400, 3600]]}),
        auto(s(0, 1, 2, 9), {gaps: {a: 5}}),               // automatisch: 7 s ohne Wert bei 1 s Takt
        auto(s(0, 600, 1200), {gaps: {a: 1800}}),
        auto(s(0, 9000), {gaps: {a: null}}),
      ]));"""
    r = subprocess.run(["node", "-e", js, os.path.abspath(os.path.join(ROOT, "app/static/chart.js"))], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [True, False, False, False, True, False, False, True, True, False, False]
