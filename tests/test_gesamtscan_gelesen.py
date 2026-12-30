"""Befunde aus dem Gesamtscan vom 30.12.2026, die erst nur gelesen und dann am Code bestätigt wurden."""
import http.server
import io
import json
import threading
import time
import zipfile

import pytest

from app import auth, devtemplates, secretutil, store
from app.plugins import _ets, _http, http_sources, keba, load_plugins, mqtt, opcua
from app.targets import InfluxTarget, _lp


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    monkeypatch.setattr(auth, "PBKDF2_ITER", 1000)
    auth._FAILS.clear()
    load_plugins()
    store.db()
    yield
    if store._db is not None:
        store._db.close()
    store._db = None


# ---------------------------------------------------------------- ETS
def _projekt(zero: bytes, extra=0) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("P-0001/0.xml", zero)
        z.writestr("P-0001/project.xml", '<P xmlns="x"><ProjectInformation GroupAddressStyle="ThreeLevel"/></P>')
        for i in range(extra):
            z.writestr(f"x/{i}", b"")
    return b.getvalue()


def test_ets_projekt_wie_bisher():
    xml = ('<KNX xmlns="x"><G><GroupRange Name="Haus"><GroupRange Name="EG"><GroupAddress Address="2305" Name="Licht" '
           'DatapointType="DPST-1-1" Description="d"><X/></GroupAddress></GroupRange><GroupRange Name=""><GroupAddress '
           'Address="2306"/></GroupRange></GroupRange><GroupAddress Address="1" Name="oben"/></G></KNX>').encode()
    assert _ets.parse(_projekt(xml)) == [
        {"ga": "1/1/1", "name": "Licht", "dpt": "1.001", "path": ["Haus", "EG"], "desc": "d"},
        {"ga": "1/1/2", "name": "1/1/2", "dpt": "", "path": ["Haus"], "desc": ""},
        {"ga": "0/0/1", "name": "oben", "dpt": "", "path": [], "desc": ""}]


def test_ets_grenzen(monkeypatch):
    lang = "n" * 100_000
    e = _ets.parse(_projekt(f'<K><GroupRange Name="{lang}"><GroupAddress Address="1" Name="{lang}"/></GroupRange></K>'.encode()))
    assert len(e[0]["name"]) == len(e[0]["path"][0]) == _ets.NAME_MAX
    monkeypatch.setattr(_ets, "MAX_ELEMENTS", 1000)
    with pytest.raises(_ets.EtsError, match="Elemente"):
        _ets.parse(b"<a>" + b"<b/>" * 2000 + b"</a>")
    monkeypatch.setattr(_ets, "MAX_ENTRIES", 50)
    with pytest.raises(_ets.EtsError, match="Dateien"):
        _ets.parse(_projekt(b"<a/>", extra=60))
    monkeypatch.setattr(_ets, "MAX_ROWS", 10)
    assert _ets.parse(b"Address;Name\n" + b"\n" * 100_000 + b"1/1/1;x\n")[0]["ga"] == "1/1/1"
    with pytest.raises(_ets.EtsError, match="Zeilen"):
        _ets.parse(b"Address;Name\n" + b"1/1/1;x\n" * 20)


def test_ets_speicher():
    """Eine XML-Datei mit vielen Elementen braucht nicht mehr ein Vielfaches ihrer Größe."""
    import tracemalloc
    data = b"<a>" + b"<b/>" * 300_000 + b"</a>"
    tracemalloc.start()
    _ets.parse(data)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 5_000_000


# ---------------------------------------------------------------- MQTT, HTTP
def test_mqtt_suchen_begrenzt(monkeypatch):
    p = mqtt.MqttPlugin({"host": "h"})
    monkeypatch.setattr(p, "_ensure_subscribed", lambda t: None)
    monkeypatch.setattr(mqtt.time, "sleep", lambda s: None)
    p.last["a/tief"] = (0, b"[" * 100_000 + b"]" * 100_000)
    p.last["b/viel"] = (0, json.dumps([1] * 200_000).encode())
    p.last["0/gut"] = (0, b'{"x": {"y": 5}}')
    p.last["1/lang"] = (0, json.dumps({"k" * 5000: 1}).encode())
    items = p.browse()
    assert len(items) == mqtt.MAX_ITEMS and items[0]["params"]["json_path"] == "x.y"
    assert all(len(i["label"]) < 1000 for i in items)


@pytest.mark.parametrize("name", ["X-Forwarded-For", "forwarded", "X-Forwarded-Proto"])
def test_kein_gefaelschter_absender(name):
    with pytest.raises(ValueError):
        _http.session({"headers": f"{name}: 1.2.3.4"})
    assert _http.session({"headers": "X-Api-Key: 1"}).headers["X-Api-Key"] == "1"


def test_ipsymcon_baum_begrenzt():
    p = http_sources.IpSymconPlugin.__new__(http_sources.IpSymconPlugin)
    calls = []

    def rpc(method, oid):
        calls.append(oid)
        return [oid, *range(len(calls) * 100, len(calls) * 100 + 100)]   # immer neue Kinder, dazu ein Kreis
    p.rpc = rpc
    assert len(p._children(0)) < 21_000 and len(calls) < 300


def test_keba_antwort_ohne_objekt():
    class Sock:
        def __init__(self):
            self.q = [b"[1]", b"5", b'{"ID": "2", "P": 1}']

        def settimeout(self, t):
            self.t = t

        def sendto(self, *a):
            pass

        def recvfrom(self, n):
            if self.t == 0:
                raise BlockingIOError
            return self.q.pop(0), ("1.1.1.1", 7090)
    p = keba.KebaUdpPlugin({"host": "x"})
    p.ip = "1.1.1.1"
    keba._SOCK["sock"] = Sock()
    try:
        assert p._report(2)["P"] == 1
    finally:
        keba._SOCK["sock"] = None


# ---------------------------------------------------------------- OPC UA
def test_opcua_zertifikat_gemerkt(db, tmp_path, monkeypatch):
    """Ein anderer Server unter derselben Adresse bekommt kein Passwort mehr."""
    import asyncio
    import socket

    from asyncua import Server, ua
    monkeypatch.setattr(opcua, "_cert_dir", lambda: str(tmp_path / "client"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    certs = []
    for i in range(2):   # zwei Zertifikate mit dem Werkzeug des Clients
        (tmp_path / f"srv{i}").mkdir()
        monkeypatch.setattr(opcua, "_cert_dir", lambda i=i: str(tmp_path / f"srv{i}"))
        certs.append(opcua.ensure_client_cert())
    (tmp_path / "client").mkdir()
    monkeypatch.setattr(opcua, "_cert_dir", lambda: str(tmp_path / "client"))
    opcua.ensure_client_cert()
    logins = []

    def run(cert, key, fn):
        ready, stop = threading.Event(), threading.Event()

        class Users:
            def get_user(self, iserver, username=None, password=None, certificate=None):
                from asyncua.crypto.permission_rules import User, UserRole
                logins.append(password)
                return User(role=UserRole.User)

        async def serve():
            srv = Server(user_manager=Users())
            await srv.init()
            srv.set_endpoint(f"opc.tcp://127.0.0.1:{port}/")
            srv.set_security_policy([ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt])
            await srv.load_certificate(cert)
            await srv.load_private_key(key)
            async with srv:
                ready.set()
                while not stop.is_set():
                    await asyncio.sleep(0.05)
        th = threading.Thread(target=lambda: asyncio.run(serve()), daemon=True)
        th.start()
        assert ready.wait(20)
        try:
            return fn()
        finally:
            stop.set()
            th.join(20)

    def connect(**kw):
        p = opcua.OpcUaPlugin({"endpoint": f"opc.tcp://127.0.0.1:{port}/", "security_policy": "Basic256Sha256",
                               "username": "u", "password": "geheim", "timeout": 5, **kw})
        try:
            p.connect()
        finally:
            p.disconnect()
    run(*certs[0], lambda: (connect(), connect()))
    known = store.get_setting(opcua.TOFU_KEY)[f"127.0.0.1:{port}"]
    assert len(known) == 64 and len(logins) == 2

    def zweiter():
        with pytest.raises(opcua.CertChanged) as e:
            connect()
        neu = str(e.value).split("jetzt: ")[1][:64]
        assert len(logins) == 2 and neu != known        # das Passwort ging nicht hinaus
        connect(tls_fingerprint=":".join(neu[i:i + 2] for i in range(0, 64, 2)).upper())   # bewusst zugelassen
    run(*certs[1], zweiter)
    assert len(logins) == 3


# ---------------------------------------------------------------- InfluxDB
def test_influx_backslash_und_zu_grosse_anfrage():
    assert (_lp("a\\"), _lp("a\\,b"), _lp("a\\b"), _lp("a b")) == ("a/", "a/,b", "a\\b", "a b")
    got = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"])).decode()
            zu_gross = len(body.splitlines()) > 2 or "riesig" in body
            if not zu_gross:
                got.extend(body.splitlines())
            self.send_response(413 if zu_gross else 204)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    t = InfluxTarget({"url": f"http://127.0.0.1:{srv.server_port}", "bucket": "b", "org": "o", "token": "t"})
    rec = [{"measurement": "m", "tags": {"connection": "c"}, "fields": {n: 1.0}, "ts_ms": i} for i, n in
           enumerate(["a", "b\\", "riesig", "d", "e", "f", "g"])]
    from app.targets import DataRejected
    try:
        with pytest.raises(DataRejected):
            t.write(rec)
    finally:
        t.close()
        srv.shutdown()
        srv.server_close()
    assert len(got) == 6 and any("b/=1" in ln for ln in got)   # nur der eine Datensatz fehlt


# ---------------------------------------------------------------- Zugangsdaten in Texten
def test_zugangsdaten_in_adresse_und_body():
    old = {"base_url": "http://u:geheim@host/api?apikey=abc&x=1", "body": '{"user": "u", "password": "ge\\"heim"}', "port": 1}
    m = secretutil.mask_params(old, [], set())
    assert "geheim" not in str(m) and "abc" not in str(m) and "heim" not in m["body"] and "x=1" in m["base_url"]
    assert secretutil.merge(dict(m), old) == old and secretutil.has_masked(m)
    with pytest.raises(secretutil.SecretReuseError):
        secretutil.merge({**m, "base_url": m["base_url"].replace("host", "fremd")}, old)
    with pytest.raises(secretutil.SecretReuseError):   # Body gleich, Ziel geändert
        secretutil.merge({"base_url": "http://fremd/", "body": m["body"]}, old)
    assert secretutil.merge({"base_url": "http://neu/", "body": "x"}, old) == {"base_url": "http://neu/", "body": "x"}
    for ok in ("http://host:80/a@b", "SELECT token FROM x", '{"tokens": 5}'):
        assert secretutil.mask_text(ok) == ok


# ---------------------------------------------------------------- Domäne, Notfall-Admin
def test_neu_vergebener_kontoname(db):
    from app import apitokens
    uid = auth.create_user({"username": "anna", "role": "admin", "source": "ad"})
    auth.check_identity(uid, "anna", "g1")
    tok, _ = apitokens.create(uid, "x", "read")
    sess = auth.new_session(uid)
    auth.check_identity(uid, "anna", "g1")
    auth.check_identity(uid, "anna", "")
    assert len(apitokens.list_tokens(uid)) == 1
    auth.check_identity(uid, "anna", "g2")
    assert not apitokens.list_tokens(uid) and auth.session_user(sess) is None


def test_gesperrt_in_anderen_verzeichnissen():
    def raw(**kw):
        return lambda a: kw.get(a)
    assert auth._locked(raw(nsAccountLock="TRUE")) and auth._locked(raw(pwdAccountLockedTime="000001010000Z"))
    assert not auth._locked(raw()) and not auth._locked(raw(pwdAccountLockedTime="20261230080000Z"))   # nur zeitweise
    assert auth._shadow_expired("1") and not auth._shadow_expired("-1") and not auth._shadow_expired(None)
    assert not auth._shadow_expired(str(int(time.time() // 86400) + 5))


def test_notfall_passwort_gilt_nicht_ewig(db, monkeypatch):
    monkeypatch.setattr(auth, "ENV_USER", "admin")
    monkeypatch.setattr(auth, "ENV_PASS", "erstes-passwort")
    uid = auth.env_admin_user("erstes-passwort")["id"]
    monkeypatch.setattr(auth, "ENV_PASS", "zweites-passwort")
    auth.sync_env_admin()
    assert not auth.check_pw("erstes-passwort", auth.get_user(uid)["pw_hash"])
    assert auth.check_pw("zweites-passwort", auth.get_user(uid)["pw_hash"])
    monkeypatch.setattr(auth, "ENV_PASS", "")
    auth.sync_env_admin()                      # einziger Admin: nicht aussperren
    assert auth.login("admin", "zweites-passwort")["id"] == uid
    auth.create_user({"username": "chef", "pw_hash": auth.hash_pw("x"), "role": "admin"})
    auth.sync_env_admin()
    with pytest.raises(auth.LoginError):
        auth.login("admin", "zweites-passwort")


def test_eigenes_passwort_bleibt(db, monkeypatch):
    monkeypatch.setattr(auth, "ENV_USER", "admin")
    monkeypatch.setattr(auth, "ENV_PASS", "erstes-passwort")
    uid = auth.env_admin_user("erstes-passwort")["id"]
    auth.update_user(uid, {"pw_hash": auth.hash_pw("eigenes")})
    monkeypatch.setattr(auth, "ENV_PASS", "")
    auth.sync_env_admin()
    assert auth.login("admin", "eigenes")["id"] == uid


# ---------------------------------------------------------------- Mengen
def test_vorlagen_und_ansichten_begrenzt(db, monkeypatch):
    monkeypatch.setattr(devtemplates, "MAX_TOTAL", 500)
    with pytest.raises(devtemplates.TemplateError, match="zu groß"):
        devtemplates.add({"name": "x", "type": "modbus_tcp", "variables": [{"name": "v" * 600}]})


def test_formel_zustand_geloeschter_variablen(db):
    from app.plugins import formula
    p = formula.FormulaPlugin({})
    p.connect()
    cid = store.create_connection({"name": "f", "type": "formula", "params": {}})
    vid = store.create_variable(cid, {"name": "v", "params": {"formula": "1"}})
    p._tstate[vid] = {"a": 1}
    p._dirty.add(vid)
    p._save(vid, True)
    assert store.get_setting(p._skey(vid)) == {"a": 1}
    store.delete_variable(vid)
    p._dirty.add(vid)
    p.flush()
    assert store.get_setting(p._skey(vid)) is None


def test_benachrichtigung_ist_text(monkeypatch):
    import apprise

    from app import notify
    seen = {}
    monkeypatch.setattr(notify, "get_cfg", lambda: {"lang": "de"})
    monkeypatch.setattr(apprise.Apprise, "notify", lambda self, **kw: seen.update(kw) or True)
    notify.send([{"name": "x", "type": "apprise", "params": {"url": "json://127.0.0.1"}}], "t", "<b>x</b>")
    assert seen["body_format"] == "text"


# ---------------------------------------------------------------- Prüfung vor v0.33.0
def test_notfall_admin_aus_alter_version(db, monkeypatch):
    """Datensätze aus v0.32 haben keinen Merker. Er wird beim Start nachgetragen, solange das Passwort noch stimmt."""
    monkeypatch.setattr(auth, "ENV_USER", "admin")
    monkeypatch.setattr(auth, "ENV_PASS", "altes-passwort")
    uid = auth.create_user({"username": "admin", "pw_hash": auth.hash_pw("altes-passwort"), "role": "admin"})
    auth.create_user({"username": "chef", "pw_hash": auth.hash_pw("x"), "role": "admin"})
    auth.sync_env_admin()
    monkeypatch.setattr(auth, "ENV_PASS", "neues-passwort")
    auth.sync_env_admin()
    h = auth.get_user(uid)["pw_hash"]
    assert auth.check_pw("neues-passwort", h) and not auth.check_pw("altes-passwort", h)


def test_zugangsdaten_in_variablen(db):
    from fastapi.testclient import TestClient

    from app import main, mcp_server
    uid = auth.create_user({"username": "b", "pw_hash": "", "role": "admin"})
    c = TestClient(main.app, cookies={"dc_session": auth.new_session(uid)}, headers={"X-DC": "1"})
    cid = store.create_connection({"name": "h", "type": "http_json", "enabled": 0, "params": {"base_url": "http://a/"}})
    par = {"path": "x?token=GEHEIM&y=1", "json_path": "v"}
    url = f"/api/connections/{cid}/variables"
    vid = c.post(url, json={"name": "v", "params": par}).json()["id"]

    def gespeichert():
        return store.get_variable(vid)["params"]["path"]
    liste = c.get("/api/connections").json()
    maskiert = liste[0]["variables"][0]["params"]
    csv = c.get(url + ".csv").content
    assert "GEHEIM" not in str(liste) and b"GEHEIM" not in csv and maskiert["path"] == "x?token=********&y=1"
    # unverändert zurückgeschickt bleibt der gespeicherte Wert, auf allen Wegen
    assert c.put(f"/api/variables/{vid}", json={"name": "v", "params": maskiert, "scale": 2}).status_code == 200
    assert c.post(url + ".csv", content=csv).json()["updated"] == 1
    assert c.post(url + "/bulk-update", json={"ids": [vid], "set": {"params": maskiert}}).status_code == 200
    assert gespeichert() == par["path"]
    # umgebogen oder kopiert: neu eingeben
    fremd = {**maskiert, "path": "http://fremd/?token=********"}
    assert c.put(f"/api/variables/{vid}", json={"name": "v", "params": fremd}).status_code == 400
    assert c.post(url + "/bulk-update", json={"ids": [vid], "set": {"params": fremd}}).status_code == 400
    assert c.post(url, json={"name": "kopie", "params": maskiert}).status_code == 400
    # andere Adresse der Verbindung nähme das Token aus der Variable mit
    neu = {"name": "h", "type": "http_json", "enabled": False, "params": {"base_url": "http://fremd/"}}
    r = c.put(f"/api/connections/{cid}", json=neu)
    assert r.status_code == 400 and "GEHEIM" not in r.text and "„v“" in r.json()["detail"]
    assert c.post(f"/api/connections/{cid}/diagnose", json={"params": neu["params"]}).status_code == 400
    assert c.put(f"/api/connections/{cid}", json={**neu, "params": {"base_url": "http://a/"}}).status_code == 200
    assert gespeichert() == par["path"] and mcp_server.secretutil.mask_var(par) == maskiert


def test_redact_kennt_api_key_mit_bindestrich():
    from app import diag
    s = diag.redact("GET http://a/?api-key=G1&access_key=G2&client_secret=G3&apikey=G4&key=x")
    assert "G" not in s[3:] and "key=x" in s
