"""Tests für das zusätzliche Sicherungsziel (app/remote_backup.py).

Ausführen:  python -m pytest tests
Der WebDAV-Test braucht wsgidav und cheroot (pip install wsgidav cheroot), sonst wird er übersprungen.
"""
import os
import socket
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import backup, remote_backup as rb, store  # noqa: E402
from app.secretutil import SECRET, SecretReuseError  # noqa: E402

PW = "eine-lange-passphrase"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.delenv("BACKUP_DIR", raising=False)
    monkeypatch.delenv(rb.ENV_PASS, raising=False)
    monkeypatch.setattr(store, "_db", None)
    monkeypatch.setattr(backup, "_version", "0.24.0")
    rb._state.update(last_ok=None, last_error="", fails=0)
    store.db()
    yield tmp_path
    if store._db is not None:
        store._db.close()
    store._db = None


class Fake(rb._Target):
    files: dict = {}

    def list(self):
        return list(Fake.files)

    def put(self, name, data):
        Fake.files[name] = data

    def delete(self, name):
        Fake.files.pop(name, None)


@pytest.fixture()
def fake(monkeypatch):
    Fake.files = {}
    monkeypatch.setitem(rb._CLASSES, "webdav", Fake)
    return Fake.files


def _cfg(**kw):
    c = {"enabled": True, "type": "webdav", "params": {"url": "https://dav.example/backup", "user": "u", "password": "geheim"},
         "keep": 2, "encrypt": False, "passphrase": ""}
    c.update(kw)
    return c


def test_abgleich_und_aufbewahrung(db, fake):
    rb.save(_cfg())
    names = []
    for i in range(3):
        names.append(backup.create("auto")["name"])
        time.sleep(1.05)
    man = backup.create("manuell")["name"]
    r = rb.sync()
    assert r["sent"] == 3          # nur die 2 neuesten automatischen + manuelle
    assert set(fake) == {names[1], names[2], man}
    # alte automatische am Ziel werden gelöscht, manuelle bleiben
    fake["auto-20000101-000000.db"] = b"x"
    r = rb.sync()
    assert r == {"sent": 0, "deleted": 1, "remote_count": 3}
    assert man in fake


def test_verschluesselt_und_wieder_hochladen(db, fake):
    rb.save(_cfg(encrypt=True, passphrase=PW))
    name = backup.create("manuell")["name"]
    rb.sync()
    data = fake[name + ".zip"]
    assert data[:2] == b"PK" and b"SQLite format 3" not in data
    with pytest.raises(rb.RemoteError, match="Falsche"):
        rb.decrypt(data, "falsche-passphrase", backup.MAX_UPLOAD)
    plain = rb.decrypt(data, PW, backup.MAX_UPLOAD)
    assert plain.startswith(b"SQLite format 3")
    assert backup.save_upload(plain)["name"].startswith("upload-")


def test_passphrase_pflicht_und_maskiert(db, fake, monkeypatch):
    with pytest.raises(rb.RemoteError, match="mindestens"):
        rb.save(_cfg(encrypt=True, passphrase="kurz"))
    m = rb.save(_cfg(encrypt=True, passphrase=PW))
    assert m["passphrase"] == SECRET and m["params"]["password"] == SECRET
    # maskierte Werte zurückschicken behält die gespeicherten
    rb.save({**_cfg(encrypt=True, passphrase=SECRET), "params": {**_cfg()["params"], "password": SECRET}})
    assert rb.cfg()["passphrase"] == PW and rb.cfg()["params"]["password"] == "geheim"
    # Adresse ändern mit maskiertem Passwort ist verboten
    with pytest.raises(SecretReuseError):
        rb.save({**_cfg(), "params": {"url": "https://boese.example/", "user": "u", "password": SECRET}})
    # Umgebungsvariable hat Vorrang
    monkeypatch.setenv(rb.ENV_PASS, "aus-der-umgebung-123")
    assert rb.passphrase() == "aus-der-umgebung-123"


def test_eingaben_pruefen(db):
    with pytest.raises(rb.RemoteError):
        rb.save(_cfg(type="ftp"))
    with pytest.raises(rb.RemoteError, match="Zugangsdaten"):
        rb.save(_cfg(params={"url": "https://u:p@dav.example/"}))
    with pytest.raises(rb.RemoteError, match=r"\.\."):
        rb.save({**_cfg(), "type": "smb", "params": {"server": "nas", "share": "b", "path": "a/../../x"}})
    with pytest.raises(rb.RemoteError, match="ohne Pfad"):
        rb.save({**_cfg(), "type": "s3", "params": {"endpoint": "https://s3.example/bucket", "bucket": "b",
                                                    "access_key": "a", "secret_key": "s"}})


def test_fehler_ohne_geheimnisse(db, monkeypatch):
    rb.save(_cfg(encrypt=True, passphrase=PW))

    class Boom(rb._Target):
        def list(self):
            raise OSError(f"kaputt geheim {PW}")
    monkeypatch.setitem(rb._CLASSES, "webdav", Boom)
    with pytest.raises(rb.RemoteError) as e:
        rb.sync()
    assert "geheim" not in str(e.value) and PW not in str(e.value)
    assert rb.last_error() and rb._state["fails"] == 1


def test_listener_nach_sicherung(db, fake):
    rb.save(_cfg())
    rb._kick.clear()
    if rb._on_created not in backup.listeners:
        backup.listeners.append(rb._on_created)
    backup.create("manuell")
    assert rb._kick.is_set()
    rb._kick.clear()


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_webdav_echt(db, tmp_path):
    pytest.importorskip("wsgidav")
    pytest.importorskip("cheroot")
    from cheroot import wsgi
    from wsgidav.wsgidav_app import WsgiDAVApp
    root = tmp_path / "dav"
    root.mkdir()
    app = WsgiDAVApp({"provider_mapping": {"/": str(root)}, "verbose": 0, "logging": {"enable": False},
                      "simple_dc": {"user_mapping": {"*": {"u": {"password": "geheim"}}}},
                      "http_authenticator": {"domain_controller": None, "accept_basic": True, "accept_digest": False,
                                             "default_to_digest": False}})
    port = _free_port()
    server = wsgi.Server(("127.0.0.1", port), app)
    th = threading.Thread(target=server.start, daemon=True)
    th.start()
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        c = _cfg(params={"url": f"http://127.0.0.1:{port}/sicherung", "user": "u", "password": "geheim"},
                 encrypt=True, passphrase=PW)
        assert rb.test(c)["ok"]
        rb.save(c)
        name = backup.create("manuell")["name"]
        assert rb.sync()["sent"] == 1
        assert (root / "sicherung" / (name + ".zip")).exists()
        assert not (root / "sicherung" / rb.TEST_NAME).exists()
        bad = rb.test({**c, "params": {**c["params"], "password": "falsch"}})
        assert not bad["ok"] and "401" in bad["result"]
    finally:
        server.stop()
