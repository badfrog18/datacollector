"""Kleine Härtungen aus der Sicherheitsprüfung zu v0.25.0: Passwort-Hash, HSTS, maskierte Header."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import auth, secretutil, store  # noqa: E402
from app.plugins import load_plugins  # noqa: E402

load_plugins()

S = secretutil.SECRET


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    auth._FAILS.clear()
    store.db()
    yield
    if store._db is not None:
        store._db.close()
    store._db = None


def test_old_hash_is_upgraded_on_login(db, monkeypatch):
    monkeypatch.setattr(auth, "PBKDF2_ITER", 1000)
    old = auth.hash_pw("Passwort123!")
    uid = auth.create_user({"username": "max", "pw_hash": old, "role": "admin"})
    monkeypatch.setattr(auth, "PBKDF2_ITER", 3000)
    assert auth.pw_outdated(old)
    with pytest.raises(auth.LoginError):
        auth.login("max", "falsch")
    assert auth.get_user(uid)["pw_hash"] == old            # nur nach richtiger Anmeldung
    auth.login("max", "Passwort123!")
    new = auth.get_user(uid)["pw_hash"]
    assert new != old and new.split("$")[1] == "3000" and not auth.pw_outdated(new)
    assert auth.login("max", "Passwort123!")["username"] == "max"
    assert auth.get_user(uid)["pw_hash"] == new            # kein erneutes Umstellen


def test_default_rounds():
    assert auth.PBKDF2_ITER >= 600_000


def test_hsts_only_over_https(db):
    from fastapi.testclient import TestClient
    from app import main
    c = TestClient(main.app)
    assert "strict-transport-security" not in c.get("/health").headers
    assert c.get("/health", headers={"X-Forwarded-Proto": "https"}).headers["strict-transport-security"] == "max-age=31536000"


def test_header_values_masked_and_merged():
    old = {"url": "http://a/x", "headers": "X-Api-Key: geheim\nAccept: a/b\nohne-doppelpunkt"}
    shown = secretutil.mask_headers(old["headers"])
    assert shown == f"X-Api-Key: {S}\nAccept: {S}\nohne-doppelpunkt" and secretutil.has_masked({"headers": shown})
    # unverändert zurück -> gespeicherte Werte; einzelne Zeile neu, eine gelöscht, Groß/Klein egal
    assert secretutil.merge({"url": "http://a/x", "headers": shown}, old)["headers"] == old["headers"]
    m = secretutil.merge({"url": "http://a/x", "headers": f"x-api-key: {S}\nX-Neu: 1"}, old)
    assert m["headers"] == "x-api-key: geheim\nX-Neu: 1"
    # Adresse geändert -> Werte müssen neu eingegeben werden (sonst ließen sie sich an einen eigenen Server schicken)
    with pytest.raises(secretutil.SecretReuseError):
        secretutil.merge({"url": "http://boese/x", "headers": shown}, old)
    assert secretutil.merge({"url": "http://boese/x", "headers": "X-Api-Key: neu"}, old)["headers"] == "X-Api-Key: neu"
    # maskierte Zeile ohne gespeicherten Wert
    with pytest.raises(secretutil.SecretReuseError):
        secretutil.merge({"url": "http://a/x", "headers": f"X-Fremd: {S}"}, old)
    assert not secretutil.has_masked({"headers": "A: b"}) and not secretutil.has_masked(None)


def test_connections_api_masks_headers(db):
    from fastapi.testclient import TestClient
    from app import main
    uid = auth.create_user({"username": "ed", "pw_hash": "", "role": "bearbeiter"})
    c = TestClient(main.app, cookies={"dc_session": auth.new_session(uid)}, headers={"X-DC": "1"})
    body = {"name": "API", "type": "http_json", "enabled": False, "interval_s": 5,
            "params": {"base_url": "http://127.0.0.1/x", "headers": "X-Api-Key: geheim"}}
    r = c.post("/api/connections", json=body)
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    got = next(x for x in c.get("/api/connections").json() if x["id"] == cid)
    assert got["params"]["headers"] == f"X-Api-Key: {S}" and "geheim" not in c.get("/api/connections").text
    body["params"] = {**got["params"]}
    assert c.put(f"/api/connections/{cid}", json=body).status_code == 200
    assert store.get_connection(cid)["params"]["headers"] == "X-Api-Key: geheim"
    body["params"]["base_url"] = "http://127.0.0.2/x"
    assert c.put(f"/api/connections/{cid}", json=body).status_code == 400
    assert c.post("/api/connections", json={**body, "name": "Kopie"}).status_code == 400


def test_reload_symbols_audit_und_fehlendes_plugin():
    from fastapi import HTTPException
    from app import main
    assert main._audit_text("/api/connections/5/reload-symbols") == "Symboltabelle neu laden angefordert"
    with pytest.raises(HTTPException) as e:
        main._plugin_of({"type": "gibt_es_nicht"})
    assert e.value.status_code == 409
