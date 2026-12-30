"""Korrekturen aus dem Sicherheitsscan vom 30.12.2026 (F3, F4, F5, F7, F9, F14)."""
import subprocess
import types

import pytest

from app import auth, store, targets
from app.internal_db import SqliteTarget
from app.plugins import REGISTRY, _sql, load_plugins, mqtt, s7plus
from app.targets import TARGET_TYPES

SEC = "********"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    auth._FAILS.clear()
    load_plugins()
    store.db()
    yield
    if store._db is not None:
        store._db.close()
    store._db = None


def _client(role):
    from fastapi.testclient import TestClient
    from app import main
    uid = auth.create_user({"username": role, "pw_hash": "", "role": role})
    return TestClient(main.app, cookies={"dc_session": auth.new_session(uid)}, headers={"X-DC": "1"})


# ---------------------------------------------------------------- F4
def test_typwechsel_gibt_passwort_nicht_preis(db):
    c = _client("bearbeiter")
    base = {"name": "m", "enabled": False, "interval_s": 5}
    par = {"host": "h", "port": 1883, "username": "u", "password": "GEHEIM"}
    cid = store.create_connection({**base, "type": "mqtt", "params": par})
    masked = {**par, "password": SEC}
    for t, cls in REGISTRY.items():
        if t == "mqtt":
            continue
        p = {**masked, **{f.key: "x" for f in cls.connection_fields if f.required and f.key not in masked}}
        r = c.put(f"/api/connections/{cid}", json={**base, "type": t, "params": p})
        assert r.status_code in (400, 403), t
        assert "GEHEIM" not in r.text + c.get("/api/connections").text, t
    # gleicher Typ: gespeichertes Passwort bleibt; anderer Typ mit neuem Passwort: erlaubt
    assert c.put(f"/api/connections/{cid}", json={**base, "type": "mqtt", "params": masked}).status_code == 200
    assert store.get_connection(cid)["params"]["password"] == "GEHEIM"
    assert c.put(f"/api/connections/{cid}", json={**base, "type": "modbus_tcp", "params": {"host": "h"}}).status_code == 200


def test_fremde_passwortfelder_maskiert(db):
    """Reste eines früheren Typs und Typen ohne geladenes Plugin."""
    c = _client("admin")
    for i, t in enumerate(("modbus_tcp", "gibtsnicht")):
        store.create_connection({"name": f"c{i}", "type": t, "params": {"host": "h", "password": "GEHEIM", "v3_auth_pw": "GEHEIM",
                                                                        "headers": "X-Key: GEHEIM"}})
    r = c.get("/api/connections")
    assert "GEHEIM" not in r.text and all(x["params"]["host"] == "h" for x in r.json())


def test_datenbank_typwechsel(db):
    c = _client("admin")
    par = {"host": "h", "port": 1, "database": "d", "user": "u", "password": "GEHEIM"}
    tid = store.create_target({"name": "pg", "type": "postgres", "enabled": False, "params": par})
    for t, cls in TARGET_TYPES.items():
        if t == "postgres":
            continue
        p = {**par, "password": SEC, **{f.key: "x" for f in cls.fields if f.required and f.key not in par}}
        body = {"name": "pg", "type": t, "enabled": False, "params": p}
        assert c.put(f"/api/targets/{tid}", json=body).status_code == 400, t
        assert c.post(f"/api/targets/test?id={tid}", json=body).status_code == 400, t


# ---------------------------------------------------------------- F9
def _rec(v, **kw):
    return {"measurement": "m\ud800", "tags": {"connection": "c", "t\ud800": "x\udfff"}, "fields": {"f\ud800": v}, "ts_ms": 1000,
            "unit": "W\ud800", **kw}


def test_surrogat_influx2():
    got = []
    t = targets.InfluxTarget({"url": "http://x", "bucket": "b", "unit_tag": True})
    t._wcli = object()
    t._wapi = types.SimpleNamespace(write=lambda record, **k: got.extend(p.to_line_protocol() for p in record))
    t.write([_rec("a\ud800"), _rec(1.5)])
    assert len(got) == 2 and all(x.encode("utf-8") for x in got) and "a\ufffd" in got[0]


def test_surrogat_interne_datenbank(db):
    t = SqliteTarget({"file": "w.db"})
    try:
        t.write([_rec("a\ud800"), _rec(2.0, measurement="sps", ts_ms=2000)])
        rows = t.conn.execute("SELECT s.measurement, s.tags, w.num, w.txt FROM werte w JOIN serien s ON s.id=w.sid ORDER BY zeit").fetchall()
    finally:
        t.close()
    assert [tuple(r)[2:] for r in rows] == [(None, "a\ufffd"), (2.0, None)]


# ---------------------------------------------------------------- F14
def _msg(p, topic, payload):
    p._on_message(None, None, types.SimpleNamespace(topic=topic, payload=payload))


def test_mqtt_speicher_begrenzt(monkeypatch, caplog):
    monkeypatch.setattr(mqtt, "MAX_BYTES", 100_000)
    monkeypatch.setattr(mqtt, "MAX_TOPICS", 50)
    p = mqtt.MqttPlugin({"host": "x"})
    p.subscribed = {"pv/leistung", "tele/#"}
    _msg(p, "pv/leistung", b"42")
    for i in range(500):
        _msg(p, f"tele/{i}", bytes(5000))
        assert p._bytes <= 100_000 and len(p.last) <= 50
    assert p._bytes == sum(mqtt._cost(t, v) for t, (_, v) in p.last.items())
    assert p.last["pv/leistung"][1] == b"42" and "tele/499" in p.last and "tele/0" not in p.last
    assert sum("Topic-Filter" in r.message for r in caplog.records) == 1


def test_mqtt_zu_grosse_nachricht(monkeypatch):
    monkeypatch.setattr(mqtt, "MAX_MSG", 10)
    p = mqtt.MqttPlugin({"host": "x"})
    p.connected.set()
    p.subscribed = {"a"}
    var = [{"id": 1, "topic": "a"}]
    _msg(p, "a", b"1")
    assert p.read(var) == {1: 1}
    _msg(p, "a", b"x" * 11)
    assert "zu groß" in str(p.read(var)[1])      # nicht still den alten Wert weiterschreiben
    _msg(p, "a", b"2")
    assert p.read(var) == {1: 2}


# ---------------------------------------------------------------- F3
@pytest.mark.parametrize("dialect,sql", [
    ("mssql", "SELECT 1 /*'*/ DELETE FROM t COMMIT /*'*/"),
    ("mssql", "SELECT 1 AS [a'b] DELETE FROM t COMMIT --'"),
    ("mssql", "SELECT 1 AS [a]]'b] DELETE FROM t COMMIT --'"),
    ("mssql", "SELECT 1 AS \"a'b\" DELETE FROM t --'"),
    ("mssql", "SELECT 1 --'\n DELETE FROM t --'"),
    ("mssql", "SELECT 1 /*/*'*/'*/ DELETE FROM t --'"),
    ("mssql", "SELECT 'x\\' DELETE FROM t --'"),
    ("mariadb", "SELECT 'x\\'' INTO OUTFILE '/tmp/x' -- '"),
    ("mariadb", "SELECT 1 /*!50000 INTO OUTFILE '/tmp/x' */"),
    ("mariadb", "SELECT 1 #'\n INTO OUTFILE '/tmp/x'"),
    ("mariadb", "SELECT `a'b` INTO OUTFILE \"/tmp/x\" -- '"),
    ("mariadb", "SELECT 1 /*/*'*/ INTO OUTFILE '/tmp/x'"),
    ("postgres", "SELECT E'x\\'' DELETE FROM t --'"),
    ("postgres", "SELECT $a$'$a$ DELETE FROM t --'"),
    ("postgres", "SELECT 'offen"),
])
def test_schreibschutz_nicht_taeuschbar(dialect, sql):
    assert _sql.check_readonly(sql, dialect)
    assert _sql.check_readonly(sql)


@pytest.mark.parametrize("dialect,sql", [
    ("mssql", "SELECT TOP 1 [wert] FROM [dbo].[t] WHERE pfad = 'C:\\update\\' ORDER BY zeit DESC"),
    ("mssql", "SELECT 'it''s update' -- Kommentar\nFROM t"),
    ("mariadb", "SELECT `a` FROM `d`.`t` WHERE x = 'a\\\\' AND y = \"b\" LIMIT 1"),
    ("mariadb", "SELECT 5--1"),
    ("postgres", "SELECT \"a\" FROM t WHERE x = 'delete' AND y = ARRAY['a','b'] AND z = 'C:\\'"),
    ("postgres", "SELECT data->>'set' FROM t WHERE x ~ E'\\\\d+'"),
    ("postgres", "WITH a AS (SELECT 1) SELECT * FROM a /* Notiz */;"),
])
def test_schreibschutz_laesst_leseabfragen_durch(dialect, sql):
    assert _sql.check_readonly(sql, dialect) is None


# ---------------------------------------------------------------- F5
def test_import_prueft_zahlen_vor_dem_loeschen(db):
    c = _client("admin")
    store.create_connection({"name": "alt", "type": "simulator"})
    var = {"name": "v", "params": {}}
    bad = "<img src=x>"
    for conn in ({"interval_s": bad}, {"variables": [{**var, "scale": bad}]}, {"variables": [{**var, "offset": "nan"}]},
                 {"variables": [{**var, "interval_s": bad}]}, {"variables": [{**var, "write": {"deadband": bad}}]},
                 {"variables": [{**var, "meter": {"rollover": bad}}]}, {"variables": "x"}, {"write": {"heartbeat_s": bad}}):
        r = c.post("/api/import?replace=true", json={"connections": [{"name": "n", "type": "simulator", **conn}]})
        assert r.status_code == 400, conn
        assert [x["name"] for x in store.list_connections()] == ["alt"]
    r = c.post("/api/import", json={"connections": [{"name": "n", "type": "simulator", "interval_s": "2.5",
                                                     "variables": [{**var, "scale": "0.1", "offset": None}]}]})
    assert r.status_code == 200
    n = next(x for x in store.export_all()["connections"] if x["name"] == "n")
    assert n["interval_s"] == 2.5 and n["variables"][0]["scale"] == 0.1 and n["variables"][0]["offset"] == 0


def test_export_laesst_sich_wieder_einspielen(db):
    c = _client("admin")
    cid = store.create_connection({"name": "n", "type": "simulator", "interval_s": 1, "write": {"mode": "aenderung", "deadband": 1}})
    store.create_variable(cid, {"name": "v", "scale": 2, "meter": {"kind": "gas", "rollover": 100, "max_per_h": 0}})
    data = c.get("/api/export").json()
    assert c.post("/api/import?replace=true", json=data).status_code == 200
    v = store.export_all()["connections"][0]["variables"][0]
    assert v["scale"] == 2 and v["meter"]["rollover"] == 100


# ---------------------------------------------------------------- F7
@pytest.fixture()
def plc(tmp_path, monkeypatch):
    """SPS-Emulator der Bibliothek mit TLS und Schutzstufe; merkt sich, ob eine Anmeldung ankam."""
    from s7commplus.protocol import ProtocolVersion
    from s7commplus.server import S7CommPlusServer
    running, logins = [], []

    def cert(name):
        crt, key = str(tmp_path / f"{name}.crt"), str(tmp_path / f"{name}.key")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", f"/CN={name}", "-days", "2",
                        "-keyout", key, "-out", crt], check=True, capture_output=True)
        return crt, key

    def start(name, port=0):
        crt, key = cert(name)
        srv = S7CommPlusServer(protocol_version=ProtocolVersion.V2)
        srv.start("127.0.0.1", port, use_tls=True, tls_cert=crt, tls_key=key)
        running.append(srv)
        return srv

    from s7commplus.connection import S7CommPlusConnection
    monkeypatch.setattr(S7CommPlusConnection, "authenticate", lambda self, pw, user="": logins.append(pw))
    yield start, logins
    for s in running:
        s.stop()


def test_s7_passwort_nur_an_gemerktes_zertifikat(db, plc):
    start, logins = plc
    srv = start("echt")
    port = srv.port
    par = {"host": "127.0.0.1", "port": port, "password": "geheim"}

    def connect(**kw):
        p = s7plus.S7PlusPlugin({**par, **kw})
        p.connect()
        p.disconnect()
    connect()                                       # erstes Verbinden merkt sich das Zertifikat
    connect()                                       # gleiche SPS: geht weiter
    assert logins == ["geheim", "geheim"]
    known = store.get_setting("s7_tofu")[f"127.0.0.1:{port}"]
    srv.stop()
    srv2 = start("angreifer", port)
    with pytest.raises(ConnectionError, match="hat sich geändert.*Gemerkt: " + known) as e:
        connect()
    assert len(logins) == 2                         # Passwort ging nicht an die fremde SPS
    new = str(e.value).split("jetzt: ")[1][:64]
    with pytest.raises(ConnectionError, match="ohne TLS"):
        connect(tls="aus")
    connect(tls_fingerprint=new)                    # Weg aus der Meldung funktioniert
    assert len(logins) == 3
    srv2.stop()
