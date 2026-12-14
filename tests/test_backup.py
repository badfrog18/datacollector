"""Tests für die automatische Konfig-Sicherung (app/backup.py).

Ausführen:  python -m pytest tests
"""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import backup, store  # noqa: E402


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.delenv("BACKUP_DIR", raising=False)
    monkeypatch.setattr(store, "_db", None)
    monkeypatch.setattr(backup, "_version", "0.23.0")
    store.db()
    yield tmp_path
    if store._db is not None:
        store._db.close()
    store._db = None


def _add_conn(name, pw="geheim"):
    return store.create_connection({"name": name, "type": "simulator", "params": {"password": pw}})


def test_sichern_und_wiederherstellen(db):
    _add_conn("Alt")
    store.db().execute("INSERT INTO users(username,pw_hash,role) VALUES('admin','x','admin')")
    store.db().execute("INSERT INTO sessions(token,user_id,expires) VALUES('tok',1,?)", (time.time() + 3600,))
    store.db().commit()
    name = backup.create("manuell")["name"]
    assert backup.list_backups()[0]["version"] == "0.23.0"

    _add_conn("Neu")
    store.db().execute("INSERT INTO audit(ts,username,action) VALUES(1,'admin','nach der Sicherung')")
    store.set_setting("meter_state:7", {"last": 42})
    store.db().commit()
    calls = []
    res = backup.restore(name, before=lambda: calls.append("b"), after=lambda: calls.append("a"))
    assert calls == ["b", "a"]
    names = [c["name"] for c in store.list_connections()]
    assert names == ["Alt"]
    assert store.list_connections()[0]["params"]["password"] == "geheim"     # Geheimnisse bleiben erhalten
    assert store.db().execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    assert store.get_setting("backup_meta") is None
    # Laufzeitdaten bleiben aktuell
    assert store.db().execute("SELECT COUNT(*) FROM audit WHERE action='nach der Sicherung'").fetchone()[0] == 1
    assert store.get_setting("meter_state:7") == {"last": 42}
    kinds = {b["kind"] for b in backup.list_backups()}
    assert "vor-wiederherstellung" in kinds and res["safety"].startswith("vor-wiederherstellung-")


def test_sitzungen_nicht_in_sicherung(db):
    store.db().execute("INSERT INTO users(username,pw_hash,role) VALUES('admin','x','admin')")
    store.db().execute("INSERT INTO sessions(token,user_id,expires) VALUES('geheimtoken',1,?)", (time.time() + 3600,))
    store.db().commit()
    name = backup.create("manuell")["name"]
    raw = open(os.path.join(backup.backup_dir(), name), "rb").read()
    assert b"geheimtoken" not in raw


def test_aufbewahrung(db, monkeypatch):
    store.set_setting("backup_cfg", {"enabled": True, "hour": 3, "keep": 2})
    d = backup.backup_dir()
    for i in range(4):
        open(os.path.join(d, f"auto-2026120{i + 1}-030000.db"), "wb").write(b"x")
        os.utime(os.path.join(d, f"auto-2026120{i + 1}-030000.db"), (1000 + i, 1000 + i))
    open(os.path.join(d, "manuell-20261201-120000.db"), "wb").write(b"x")
    backup.prune()
    left = sorted(f for f in os.listdir(d))
    assert left == ["auto-20261203-030000.db", "auto-20261204-030000.db", "manuell-20261201-120000.db"]


@pytest.mark.parametrize("name", ["../collector.db", "auto-1.db", "x/auto-20261201-030000.db", "collector.db"])
def test_nur_gueltige_namen(db, name):
    with pytest.raises(backup.BackupError):
        backup.path_for_download(name)


def test_upload_pruefung(db):
    with pytest.raises(backup.BackupError):
        backup.save_upload(b"kein sqlite")
    name = backup.create("manuell")["name"]
    data = open(os.path.join(backup.backup_dir(), name), "rb").read()
    up = backup.save_upload(data)["name"]
    assert up.startswith("upload-")
    assert not [f for f in os.listdir(backup.backup_dir()) if f.endswith(".tmp")]


def test_upload_mit_trigger_abgelehnt(db):
    import sqlite3
    p = os.path.join(backup.backup_dir(), backup.create("manuell")["name"])
    c = sqlite3.connect(p)
    c.execute("CREATE TRIGGER t AFTER INSERT ON audit BEGIN DELETE FROM users; END")
    c.commit()
    c.close()
    with pytest.raises(backup.BackupError):
        backup.save_upload(open(p, "rb").read())


def test_neuere_version_abgelehnt(db, monkeypatch):
    name = backup.create("manuell")["name"]
    monkeypatch.setattr(backup, "_version", "0.22.0")
    with pytest.raises(backup.BackupError):
        backup.restore(name)


def test_faellig(db):
    store.set_setting("backup_cfg", {"enabled": True, "hour": 0, "keep": 14})
    assert backup._due()
    backup.create("auto")
    assert not backup._due()
    store.set_setting("backup_cfg", {"enabled": False, "hour": 0, "keep": 14})
    assert not backup._due()
