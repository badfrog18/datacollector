"""Niedrige Befunde aus dem Gesamtscan vom 30.12.2026."""
import threading
import time

import pytest

from app import auth, secretutil, store
from app.plugins import load_plugins, snmp
from app.web import dbquery, variables


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    auth._FAILS.clear()
    load_plugins()
    store.db()
    yield
    auth._FAILS.clear()
    if store._db is not None:
        store._db.close()
    store._db = None


def _client(role=None):
    from fastapi.testclient import TestClient
    from app import main
    if not role:
        return TestClient(main.app, headers={"X-DC": "1"})
    uid = auth.create_user({"username": role, "pw_hash": "", "role": role})
    return TestClient(main.app, cookies={"dc_session": auth.new_session(uid)}, headers={"X-DC": "1"})


# ---------------------------------------------------------------- Anmeldung
def test_anmeldung_verraet_keine_konten(db, monkeypatch):
    monkeypatch.setattr(auth, "PBKDF2_ITER", 1000)
    auth.create_user({"username": "zu", "pw_hash": auth.hash_pw("richtig123"), "role": "admin", "enabled": False})
    auth.create_user({"username": "auf", "pw_hash": auth.hash_pw("richtig123"), "role": "admin"})
    calls = []
    orig = auth.check_pw
    monkeypatch.setattr(auth, "check_pw", lambda *a: calls.append(a) or orig(*a))
    texte = set()
    for name in ("zu", "auf", "gibtsnicht"):
        with pytest.raises(auth.LoginError) as e:
            auth.login(name, "falsch")
        texte.add(str(e.value))
    assert texte == {"Benutzername oder Passwort falsch"} and len(calls) == 3   # überall gleich viel Rechenzeit
    with pytest.raises(auth.LoginError, match="gesperrt"):   # wer das Passwort kennt, erfährt den Grund
        auth.login("zu", "richtig123")


def test_gleichzeitige_versuche(db, monkeypatch):
    """Viele Versuche auf einmal: nach fünf falschen zählt auch ein richtiges Passwort nicht mehr."""
    los = threading.Barrier(12)

    def login(name, pw):
        los.wait(5)
        if pw == "richtig":
            time.sleep(0.3)
            return {"id": 1}
        raise auth.LoginError("falsch")
    monkeypatch.setattr(auth, "login", login)
    out = []

    def one(pw):
        try:
            out.append(auth.login_limited("chef", pw, "ip:1"))
        except Exception as e:
            out.append(type(e).__name__)
    ts = [threading.Thread(target=one, args=("richtig" if i == 0 else f"f{i}",)) for i in range(12)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out.count("LoginError") == 5 and out.count("LoginLocked") == 7


def test_notfall_admin_nicht_aussperrbar(db, monkeypatch):
    monkeypatch.setattr(auth, "ENV_USER", "admin")
    monkeypatch.setattr(auth, "ENV_PASS", "notfall-geheim")
    monkeypatch.setattr(auth, "PBKDF2_ITER", 1000)
    c = _client()
    for _ in range(5):
        auth.failed("user:admin")
    assert c.post("/api/login", json={"username": "admin", "password": "falsch"}).status_code == 429
    assert c.post("/api/login", json={"username": "admin", "password": "notfall-geheim"}).status_code == 200
    for _ in range(20):   # die Sperre je IP-Adresse gilt auch für ihn
        auth.failed("ip:testclient")
    assert _client().post("/api/login", json={"username": "admin", "password": "notfall-geheim"}).status_code == 429


def test_protokoll_nicht_verdraengbar(db, monkeypatch):
    monkeypatch.setattr(auth.eventlog, "keep", lambda: {"audit_max": 40, "audit_days": 0})
    auth.audit("chef", "Verbindung geändert/gelöscht")
    for i in range(200):
        auth.audit(f"x{i}", "Anmeldung fehlgeschlagen")
        auth.audit("betrachter", "Sprache geändert")
    rows = auth.list_audit()
    assert len(rows) == 21 and rows[-1]["username"] == "chef"
    for i in range(60):
        auth.audit("chef", "Variable geändert/gelöscht", str(i))
    assert len(auth.list_audit()) == 40
    auth.prune_audit()
    assert len(auth.list_audit()) == 40


# ---------------------------------------------------------------- Betrachter
def test_betrachter_ohne_datenbankfehler(db, monkeypatch):
    raw = "OperationalError: connection to server at db.intern failed for user sa"
    tid = store.create_target({"name": "d", "type": "sqlite", "enabled": False, "params": {"path": "x.db"}})
    from app.web import dashboards

    async def kaputt(*a, **k):
        raise dbquery.HTTPException(400, raw)
    monkeypatch.setattr(dbquery, "history", kaputt)
    vid = _client("admin").post("/api/views", json={"name": "v", "target": tid, "items": [{"c": "c", "m": "m", "f": "f"}]}).json()["id"]
    seher, bearbeiter = _client("betrachter"), _client("bearbeiter")
    auth.update_user(auth.get_user(username="betrachter")["id"], {"views": [vid]})
    q = {"start": 1, "end": 2}
    assert "db.intern" in bearbeiter.post(f"/api/views/{vid}/history", json=q).json()["detail"]
    r = seher.post(f"/api/views/{vid}/history", json=q)
    assert r.status_code == 400 and "db.intern" not in r.text and "fehlgeschlagen" in r.text
    data = {"series": {}, "extra": {"a": {"error": raw}, "b": {"m": []}}, "error": raw}
    out = str(dashboards._for_viewer(data))
    assert "db.intern" not in out and "fehlgeschlagen" in out
    assert dbquery.viewer_text("Zu viele gleichzeitige Datenbank-Abfragen – bitte gleich noch einmal").startswith("Zu viele")


def test_sql_quelle_durchsuchen_nur_admin(db):
    from app.plugins import REGISTRY
    from app.plugins._sql import SqlPlugin
    typ = next(k for k, c in REGISTRY.items() if issubclass(c, SqlPlugin))
    cid = store.create_connection({"name": "s", "type": typ, "params": {"host": "127.0.0.1", "port": 1}})
    assert _client("bearbeiter").post(f"/api/connections/{cid}/browse").status_code == 403
    assert _client("admin").post(f"/api/connections/{cid}/browse").json()["ok"] is False


# ---------------------------------------------------------------- CSV
def test_csv_ohne_formeln_und_verlustfrei(db):
    c = _client("bearbeiter")
    cid = store.create_connection({"name": "c", "type": "http_json", "params": {"url": "http://127.0.0.1/"}})
    namen = ["=1+1", "@x", "'=schon", "-5", "normal", "-[a]"]
    for n in namen:
        store.create_variable(cid, {"name": n, "params": {"json_path": "=cmd|x"}, "scale": -2.5})
    text = c.get(f"/api/connections/{cid}/variables.csv").text
    zellen = [z for ln in text.splitlines()[1:] for z in ln.split(";")]
    assert not [z for z in zellen if z[:1] in "=+-@" and z and not variables._CSV_NUMBER.fullmatch(z)]
    r = c.post(f"/api/connections/{cid}/variables.csv", content=text.encode()).json()
    assert r == {"created": 0, "updated": len(namen), "errors": []}
    assert {v["name"] for v in store.list_variables(cid)} == set(namen)
    assert all(v["params"]["json_path"] == "=cmd|x" and v["scale"] == -2.5 for v in store.list_variables(cid))


# ---------------------------------------------------------------- Sonstiges
def test_kanal_id(db):
    c = _client("admin")
    ch = {"name": "x", "type": "apprise", "params": {"url": "json://127.0.0.1/"}}
    assert c.post("/api/notify/channels", json={**ch, "id": "../../users/2"}).status_code == 422
    assert c.post("/api/notify/channels", json=ch).status_code == 200
    out = store._clean_channels({"channels": [{"id": "../x"}, {"id": "0a1b2c3d"}, "kaputt"]})["channels"]
    assert len(out) == 2 and out[0]["id"].isalnum() and out[1]["id"] == "0a1b2c3d"


def test_shelly_generation_verlangt_passwort():
    with pytest.raises(secretutil.SecretReuseError):
        secretutil.merge({"host": "a", "generation": "Gen1", "password": secretutil.SECRET},
                         {"host": "a", "generation": "Gen2+", "password": "p"})


@pytest.mark.parametrize("oid,ok", [(".1.3.6.1", True), ("1.3.6.1.2.1.1.3.0", True), ("os", False), ("PYSNMP-MIB::x", False),
                                    ("", False), ("1", False), ("1.3.", False)])
def test_snmp_nur_zahlen(oid, ok):
    if ok:
        assert snmp._oid(oid) == oid.lstrip(".")
    else:
        with pytest.raises(ValueError):
            snmp._oid(oid)
