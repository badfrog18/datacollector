"""Gerätebaum: Ordner mit bis zu vier Ebenen an den Verbindungen, nur zum Sortieren."""
import json
import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import collector, store  # noqa: E402
from app.plugins import load_plugins  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    load_plugins()
    store.db()
    yield tmp_path
    if store._db is not None:
        store._db.close()
    store._db = None


@pytest.fixture()
def env(db, monkeypatch):
    """(Client je Rolle, Liste der Starts/Stopps)"""
    from fastapi.testclient import TestClient

    from app import auth, main
    calls = []
    for f in ("start", "stop", "restart_if_running"):
        monkeypatch.setattr(collector.manager, f, lambda cid, f=f: calls.append((f, cid)))

    def client(role):
        uid = auth.create_user({"username": role, "pw_hash": "", "role": role})
        return TestClient(main.app, cookies={"dc_session": auth.new_session(uid)}, headers={"X-DC": "1"})
    return client, calls


def _new(name, folder=None, type_="simulator"):
    return store.create_connection({"name": name, "type": type_, "folder": folder})


def _folders():
    return {c["name"]: c["folder"] for c in store.list_connections()}


def test_folder_path():
    f = store.folder_path
    assert f(None) == f([]) == f(["", " "]) == []
    assert f([" Werk 1 ", "Heizung/Lüftung", ""]) == ["Werk 1", "Heizung/Lüftung"]
    assert len(f(["a", "b", "c", "d"])) == 4
    for bad in ("Werk", ["a", "b", "c", "d", "e"], ["a", "", "c"], [1], {"a": 1}, ["x" * 61], ["a\nb"]):
        with pytest.raises(ValueError):
            f(bad)


def test_old_database_gets_column(db):
    _new("SPS")
    store.db().execute("ALTER TABLE connections DROP COLUMN folder")
    store.db().commit()
    store.reopen()
    assert _folders() == {"SPS": []}


def test_move_folder(db):
    _new("A", ["Werk", "Halle 1"])
    _new("B", ["Werk", "Halle 1", "Linie", "Zelle"])
    _new("C", ["Werk", "Halle 10"])
    _new("D")
    assert store.move_folder(["Werk", "Halle 1"], ["Werk", "Halle 2"]) == 2
    assert _folders() == {"A": ["Werk", "Halle 2"], "B": ["Werk", "Halle 2", "Linie", "Zelle"], "C": ["Werk", "Halle 10"], "D": []}
    with pytest.raises(ValueError):   # B käme auf fünf Ebenen: nichts ändern, auch A und C nicht
        store.move_folder(["Werk"], ["Kunde", "Werk"])
    assert _folders()["A"] == ["Werk", "Halle 2"] and _folders()["C"] == ["Werk", "Halle 10"]
    assert store.move_folder(["Werk", "Halle 2"], ["Werk"]) == 2   # auflösen
    assert _folders()["A"] == ["Werk"] and _folders()["B"] == ["Werk", "Linie", "Zelle"]
    with pytest.raises(ValueError):
        store.move_folder([], ["X"])


def test_export_import(db):
    from app.web.backups import _check_import
    _new("A", ["Werk", "Halle"])
    _new("B")
    data = json.loads(json.dumps(store.export_all()))
    del data["connections"][1]["folder"]   # Export einer älteren Version
    _check_import(data)
    store.import_all(data, replace=True)
    assert _folders() == {"A": ["Werk", "Halle"], "B": []}
    data["connections"][0]["folder"] = ["a", "", "b"]
    with pytest.raises(ValueError, match="A: Ordner"):
        _check_import(data)


def test_api(env):
    client, calls = env
    c = client("bearbeiter")
    body = {"name": "A", "type": "simulator", "enabled": True}
    cid = c.post("/api/connections", json={**body, "folder": ["Werk", "Halle 1"]}).json()["id"]
    get = lambda: c.get("/api/connections").json()[0]["folder"]  # noqa: E731
    assert get() == ["Werk", "Halle 1"]
    calls.clear()
    full = {k: v for k, v in c.get("/api/connections").json()[0].items() if k not in ("id", "variables", "folder")}
    assert c.put(f"/api/connections/{cid}", json={**full, "folder": ["Werk", "Halle 2"]}).status_code == 200
    assert get() == ["Werk", "Halle 2"] and calls == []                       # nur einsortiert: Lesen läuft weiter
    assert c.put(f"/api/connections/{cid}", json={**full, "interval_s": 9}).status_code == 200
    assert get() == ["Werk", "Halle 2"] and calls == [("start", cid)]         # ältere Skripte schicken das Feld nicht
    calls.clear()
    assert c.put(f"/api/connections/{cid}", json={**full, "enabled": False, "folder": ["X"]}).status_code == 200
    assert calls == [("stop", cid)]
    calls.clear()
    for bad in (["a", "", "b"], ["a"] * 5):
        assert c.put(f"/api/connections/{cid}", json={**full, "folder": bad}).status_code == 400
        assert c.post("/api/connections/bulk-update", json={"ids": [cid], "set": {"folder": bad}}).status_code == 400
        assert c.post("/api/connections", json={"name": "Z", "type": "simulator", "folder": bad}).status_code == 400
    assert c.post("/api/connections/bulk-update", json={"ids": [cid], "set": {"folder": ["Werk"]}}).status_code == 200
    assert get() == ["Werk"] and calls == []
    assert c.post("/api/connections/move-folder", json={"folder": ["Werk"], "to": ["Kunde", "Werk"]}).json() == {"changed": 1}
    assert c.post("/api/connections/move-folder", json={"folder": ["Werk"], "to": ["X"]}).status_code == 404
    assert c.post("/api/connections/move-folder", json={"folder": ["Kunde"], "to": ["a"] * 4}).status_code == 400
    assert calls == [] and get() == ["Kunde", "Werk"]
    assert c.get("/api/v1/connections").json()[0]["folder"] == ["Kunde", "Werk"]
    assert c.get("/api/diagnostics").json()["connections"][0]["folder"] == ["Kunde", "Werk"]
    assert c.get("/api/history/series").json()["connections"][0]["folder"] == ["Kunde", "Werk"]


def test_rights(env):
    client, _ = env
    cid = _new("Q", ["Alt"], "mysql_source" if "mysql_source" in collector.REGISTRY else next(
        t for t, p in collector.REGISTRY.items() if "sql" in t))
    ed = client("bearbeiter")
    move = {"folder": ["Alt"], "to": ["Neu"]}
    assert client("betrachter").post("/api/connections/move-folder", json=move).status_code == 403
    # Einsortieren darf der Bearbeiter auch SQL-Quellen, alles andere daran weiterhin nicht
    assert ed.post("/api/connections/move-folder", json=move).status_code == 200
    assert ed.post("/api/connections/bulk-update", json={"ids": [cid], "set": {"folder": ["B"]}}).status_code == 200
    assert ed.post("/api/connections/bulk-update", json={"ids": [cid], "set": {"folder": ["C"], "interval_s": 1}}).status_code == 403
    assert ed.post("/api/connections/bulk-update", json={"ids": [cid], "action": "delete", "set": {"folder": ["C"]}}).status_code == 403
    assert _folders() == {"Q": ["B"]}


@pytest.mark.skipif(not shutil.which("node"), reason="node fehlt")
def test_tree_in_browser():
    """folderTree aus tree.js: Ordner natürlich sortiert, Anzahl samt Unterordnern."""
    with open(os.path.join(ROOT, "app/static/tree.js"), encoding="utf-8") as f:
        js = f.read() + """
      const t = folderTree([{n: 1, folder: ["W", "Halle 10"]}, {n: 2, folder: ["W", "Halle 2"]}, {n: 3}, {n: 4, folder: ["W"]}]);
      console.log(JSON.stringify([t.items.length, t.dirs[0].all.length, t.dirs[0].items[0].n, t.dirs[0].dirs.map(d => d.path),
        inFolder(["a", "b"], ["a"]), inFolder(["a"], ["a", "b"]), inFolder(undefined, []), treeOrder(t).map(c => c.n)]));"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [1, 3, 4, [["W", "Halle 2"], ["W", "Halle 10"]], True, False, True, [2, 1, 4, 3]]
