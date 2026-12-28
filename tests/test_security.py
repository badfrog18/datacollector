"""Kleine Härtungen aus der Sicherheitsprüfung zu v0.25.0: Passwort-Hash, HSTS, maskierte Header."""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.web import connections, dbquery, guard  # noqa: E402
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
    assert guard._audit_text("/api/connections/5/reload-symbols") == "Symboltabelle neu laden angefordert"
    with pytest.raises(HTTPException) as e:
        connections._plugin_of({"type": "gibt_es_nicht"})
    assert e.value.status_code == 409


# ---------------------------------------------------------------- v0.28.4 (Gemini-Prüfung, F-01 bis F-05)
import json  # noqa: E402
import threading  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402


class _Srv:
    """Kleiner HTTP-Server, merkt sich die Kopfzeilen jeder Anfrage. routes: Pfad -> (Status, Location|Body)."""

    def __init__(self, routes=None):
        self.seen, self.routes = [], routes or {}
        srv = self

        class H(BaseHTTPRequestHandler):
            def _do(self):
                n = int(self.headers.get("Content-Length") or 0)
                srv.seen.append({"path": self.path, "method": self.command, "headers": dict(self.headers),
                                 "body": self.rfile.read(n) if n else b""})
                code, val = srv.routes.get(self.path.split("?")[0], (200, {"ok": 1}))
                self.send_response(code)
                if 300 <= code < 400:
                    self.send_header("Location", val)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                body = json.dumps(val).encode()
                self.send_header("Content-Type", "application/json")
                self.send_header("Set-Cookie", "sid=geheim-cookie; Path=/")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = _do

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def last(self):
        return self.seen[-1]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture()
def two_servers():
    a, b = _Srv(), _Srv()
    yield a, b
    a.close()
    b.close()


def _http_plugin(base, **extra):
    from app.plugins.http_sources import HttpJsonPlugin
    p = HttpJsonPlugin({"base_url": base, "auth": "Basic", "username": "u", "password": "pw",
                        "headers": "X-Api-Key: geheim", "timeout": 3, **extra})
    p.connect()
    return p


def _leaks(req):
    h = {k.lower(): v for k, v in req["headers"].items()}
    return [k for k in ("authorization", "x-api-key", "cookie") if k in h]


def test_http_json_zugangsdaten_nur_an_basis_host(two_servers):
    a, b = two_servers
    p = _http_plugin(a.url + "/data", method="POST", body='{"token": "body-geheim"}')
    try:
        out = p.read([{"id": 1, "path": "/status", "json_path": "ok"},
                      {"id": 2, "path": a.url.replace("http://", "HTTP://") + "/x", "json_path": "ok"},
                      {"id": 3, "path": b.url + "/fremd", "json_path": "ok"}])
        assert out == {1: 1, 2: 1, 3: 1}
        own = [r for r in a.seen if r["path"] in ("/data/status", "/x")]
        assert len(own) == 2 and all({"authorization", "x-api-key"} <= {k.lower() for k in r["headers"]} for r in own)
        assert all(r["method"] == "POST" and b"body-geheim" in r["body"] for r in own)
        fremd = b.last()
        assert fremd["path"] == "/fremd" and not _leaks(fremd)
        assert fremd["method"] == "GET" and fremd["body"] == b""      # fremde URL ohne Methode/Body der Verbindung
    finally:
        p.disconnect()
    assert p.anon_s is None


def test_http_json_kein_downgrade_https_auf_http():
    from app.plugins._http import same_origin
    assert same_origin("http://h/x", "http://h:80/y")
    assert same_origin("http://h/x", "https://h/y")                   # Upgrade auf Standard-Ports
    assert not same_origin("https://h/x", "http://h/y")               # Downgrade
    assert not same_origin("http://h:8080/x", "https://h/y")
    assert not same_origin("http://h/x", "http://h:81/y")
    assert not same_origin("http://h/x", "http://h.evil/y")
    assert not same_origin("http://h/x", "http://u:p@evil/y")
    assert same_origin("HTTP://H/x", "http://h/y")


def test_http_redirect_entfernt_eigene_header_bei_fremdem_host(two_servers):
    a, b = two_servers
    # fremder Host = localhost statt 127.0.0.1 (Cookies gelten je Host, nicht je Port)
    a.routes.update({"/data/weg": (302, b.url.replace("127.0.0.1", "localhost") + "/ziel"), "/data/intern": (302, "/data")})
    p = _http_plugin(a.url + "/data")
    try:
        out = p.read([{"id": 1, "path": "/weg", "json_path": "ok"}])
        assert out == {1: 1} and b.last()["path"] == "/ziel" and not _leaks(b.last())
        p.read([{"id": 2, "path": "/intern", "json_path": "ok"}])     # gleicher Host: alles bleibt
        r = a.last()
        assert r["path"] == "/data" and {"authorization", "x-api-key"} <= {k.lower() for k in r["headers"]}
    finally:
        p.disconnect()


def test_http_redirect_http_auf_https_gleicher_host_behaelt_header():
    import requests
    from app.plugins._http import session
    s = session({"auth": "Basic", "username": "u", "password": "pw", "headers": "X-Api-Key: geheim"})
    assert s.secret_headers == ("X-Api-Key",)
    resp = requests.Response()
    resp.request = requests.Request("GET", "http://h/a").prepare()
    for url, keep in (("https://h/b", True), ("http://anders/b", False), ("http://h:8080/b", False)):
        prep = s.prepare_request(requests.Request("GET", url))
        assert "X-Api-Key" in prep.headers
        s.rebuild_auth(prep, resp)
        assert ("X-Api-Key" in prep.headers) is keep, url
        assert ("Authorization" in prep.headers) is keep, url


def test_lock_key_wie_anmeldung(db):
    store.set_setting("ldap", {"enabled": False})
    assert auth.user_lock_key(" Admin ") == "user:admin"
    assert auth.user_lock_key("DOM1\\admin") == auth.user_lock_key("dom2\\ADMIN") == "user:admin"
    assert auth.user_lock_key("admin@firma.local") == "user:admin@firma.local"   # ohne AD kein Abtrennen
    store.set_setting("ldap", {"enabled": True, "domain": "firma.local"})
    assert auth.user_lock_key("admin@FIRMA.local") == "user:admin"
    assert auth.user_lock_key("admin@fremd.local") == "user:admin@fremd.local"
    # derselbe Name, den auth.login/ldap_authenticate verwenden
    cfg = auth.ldap_settings()
    for n in ("DOM\\Max", "max@firma.local", " max "):
        assert auth.user_lock_key(n) == "user:" + auth._ldap_name(cfg, auth._norm_name(n)).strip().lower()


def test_fails_raeumt_auf(db, monkeypatch):
    auth.failed("ip:1.2.3.4")
    t = time.time()
    monkeypatch.setattr(auth.time, "time", lambda: t + auth.FAIL_WINDOW + 1)
    assert auth.locked("ip:1.2.3.4") == 0 and "ip:1.2.3.4" not in auth._FAILS
    assert auth.locked("user:nie") == 0 and "user:nie" not in auth._FAILS
    monkeypatch.setattr(auth, "FAIL_KEYS_MAX", 50)
    for i in range(60):
        auth.failed(f"ip:10.0.0.{i}")
    assert len(auth._FAILS) <= 51


def _basic(name, pw):
    import base64
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{pw}".encode()).decode()}


def test_basic_auth_gueltiges_zweitkonto_hebt_sperre_nicht_auf(db):
    from fastapi.testclient import TestClient
    from app import main
    auth.create_user({"username": "admin", "pw_hash": auth.hash_pw("Admin-Pass-1"), "role": "admin"})
    auth.create_user({"username": "bea", "pw_hash": auth.hash_pw("Bea-Pass-12"), "role": "betrachter"})
    c = TestClient(main.app)
    ok = lambda h: c.get("/api/me", headers=h).status_code == 200   # noqa: E731
    assert ok(_basic("bea", "Bea-Pass-12"))
    for _ in range(4):
        assert not ok(_basic("admin", "falsch"))
        assert ok(_basic("bea", "Bea-Pass-12"))              # Zweitkonto setzt nichts zurück
    assert not ok(_basic("admin", "falsch"))                  # 5. Fehlversuch -> admin gesperrt
    assert not ok(_basic("admin", "Admin-Pass-1"))            # auch mit richtigem Passwort
    assert not ok(_basic("DOM\\admin", "Admin-Pass-1"))       # Präfix umgeht die Sperre nicht
    assert ok(_basic("bea", "Bea-Pass-12"))
    # IP: 20 Fehlversuche auf verschiedene Namen, dazwischen gültige Anmeldungen -> IP gesperrt
    for i in range(15):
        assert not ok(_basic(f"x{i}", "falsch"))
        if i % 4 == 0:
            ok(_basic("bea", "Bea-Pass-12"))
    assert not ok(_basic("bea", "Bea-Pass-12"))


def test_login_seite_gemeinsamer_zaehler_mit_domaenen_praefix(db):
    from fastapi.testclient import TestClient
    from app import main
    auth.create_user({"username": "admin", "pw_hash": auth.hash_pw("Admin-Pass-1"), "role": "admin"})
    c = TestClient(main.app)
    h = {"X-DC": "1"}
    for n in ("D1\\admin", "D2\\admin", "admin", "D3\\Admin", "admin"):
        assert c.post("/api/login", json={"username": n, "password": "falsch"}, headers=h).status_code == 401
    assert c.post("/api/login", json={"username": "admin", "password": "Admin-Pass-1"}, headers=h).status_code == 429


def test_einzelnes_surrogat_bei_anmeldung_und_einrichtung(db):
    """Ein einzelnes Surrogat lässt sich nicht speichern: falsche Zugangsdaten statt Serverfehler, und es zählt mit."""
    from fastapi.testclient import TestClient
    from app import main
    c = TestClient(main.app)
    h = {"X-DC": "1", "Content-Type": "application/json"}
    for code in ("\\ud800", "ä"):
        r = c.post("/api/setup", content='{"code": "%s", "username": "a", "password": "Admin-Pass-1"}' % code, headers=h)
        assert r.status_code in (400, 401, 403), r.text
    auth._FAILS.clear()
    auth.create_user({"username": "admin", "pw_hash": auth.hash_pw("Admin-Pass-1"), "role": "admin"})
    codes = [c.post("/api/login", content=b, headers=h).status_code for b in
             ['{"username": "admin", "password": "\\ud800"}'] + ['{"username": "\\ud800", "password": "x"}'] * (auth.FAIL_MAX + 1)]
    assert codes == [401] * (auth.FAIL_MAX + 1) + [429]
    assert auth.list_audit()[0]["action"] == "Anmeldung fehlgeschlagen"


def test_modbus_vorlage_falscher_typ(db):
    from app.plugins.modbus_tcp import ModbusTcpPlugin
    c = _editor_client()
    conn = {"name": "M", "type": "modbus_tcp", "enabled": False, "interval_s": 5}
    for bad in (["x"], {"a": 1}):
        r = c.post("/api/connections", json={**conn, "params": {"host": "127.0.0.1", "template": bad}})
        assert r.status_code == 400, r.text
        p = ModbusTcpPlugin({"host": "127.0.0.1", "template": bad})   # schon gespeicherte Konfiguration
        p._request = lambda rtype, unit, start, count: [7] * count
        assert p._read_raw([{"id": 1, "address": 0, "register_type": "Holding Register (FC3)", "datatype": "UINT16"}])
    assert c.post("/api/connections", json={**conn, "params": {"host": "127.0.0.1", "template": None}}).status_code == 200


def _editor_client():
    from fastapi.testclient import TestClient
    from app import main
    uid = auth.create_user({"username": "ed", "pw_hash": "", "role": "bearbeiter"})
    return TestClient(main.app, cookies={"dc_session": auth.new_session(uid)}, headers={"X-DC": "1"})


def test_write_und_bulk_update_nur_zahlen(db):
    c = _editor_client()
    conn = {"name": "Sim", "type": "simulator", "enabled": False, "interval_s": 5, "params": {}}
    cid = c.post("/api/connections", json=conn).json()["id"]
    for w in ({"deadband": "<b>x</b>"}, {"heartbeat_s": "1\"><i>"}, {"deadband": True}, {"mode": "<u>"},
              {"heartbeat_s": 10 ** 8}, {"deadband": -1}):
        assert c.put(f"/api/connections/{cid}", json={**conn, "write": w}).status_code == 400, w
    assert c.put(f"/api/connections/{cid}", json={**conn, "write": {"mode": "aenderung", "deadband": 0.5,
                                                                     "heartbeat_s": 900}}).status_code == 200
    vid = c.post(f"/api/connections/{cid}/variables", json={"name": "v", "params": {}}).json()["id"]
    url = f"/api/connections/{cid}/variables/bulk-update"
    for st in ({"scale": "<b>x</b>"}, {"offset": "nan"}, {"scale": True}, {"offset": 1e16},
               {"write_patch": {"deadband": "<i>"}}, {"write": {"heartbeat_s": "x"}}):
        assert c.post(url, json={"ids": [vid], "set": st}).status_code == 400, st
    assert c.post(url, json={"ids": [vid], "set": {"scale": "2.5", "offset": -1, "enabled": 0,
                                                    "write_patch": {"deadband": 1}}}).status_code == 200
    v = store.get_variable(vid)
    assert v["scale"] == 2.5 and v["offset"] == -1 and v["enabled"] is False and v["write"] == {"deadband": 1}
    assert c.post(url, json={"ids": [vid], "set": {"write_patch": {"deadband": None}}}).status_code == 200
    assert store.get_variable(vid)["write"] == {}                       # None entfernt weiterhin
    r = c.post("/api/connections/bulk-update", json={"ids": [cid], "action": "update", "set": {"interval_s": "inf"}})
    assert r.status_code == 400


def test_verlauf_zeitbereich_400_statt_500(db):
    from fastapi import HTTPException
    from app import meter
    c = _editor_client()
    q = {"target": 1, "connection": "x", "measurement": "m", "fields": ["f"], "start": 0, "end": 1}
    for bad in ({"start": float("nan")}, {"end": float("inf")}):
        r = c.post("/api/history", content=json.dumps({**q, **bad}), headers={"Content-Type": "application/json"})
        assert r.status_code == 422, bad
        r = c.post("/api/history/consumption", content=json.dumps({**q, "period": "tag", **bad}),
                   headers={"Content-Type": "application/json"})
        assert r.status_code == 422, bad
    for s_, e_ in ((10, 10), (20, 10), (-1e11, 1e11), (0, 21 * 366 * 86400), (0, 1e300)):
        with pytest.raises(HTTPException) as e:
            dbquery._check_range(s_, e_)
        assert e.value.status_code == 400
    dbquery._check_range(0, 20 * 366 * 86400)
    with pytest.raises(ValueError):
        meter.bounds(float("nan"), 1, "tag")
    with pytest.raises(ValueError):
        meter.bounds(1e300, 1e300, "jahr")
    assert len(meter.bounds(0, 1e10, "stunde")) <= 2002


def test_retention_flux_text_maskiert_interpolation():
    from app.retention import InfluxBackend
    assert InfluxBackend._s('a${b}"c') == '"a\\${b}\\"c"'


def test_remote_backup_liest_hoechstens_max_size():
    from app import remote_backup
    z = remote_backup.encrypt("x.db", b"A" * 5000, "pw")
    with pytest.raises(remote_backup.RemoteError):
        remote_backup.decrypt(z, "pw", 4999)
    assert remote_backup.decrypt(z, "pw", 5000) == b"A" * 5000


def test_basic_auth_sperre_ohne_benutzername_im_log(caplog):
    """Im Namensfeld landet manchmal ein Passwort: Die Warnung bleibt im dauerhaften Log, der Name nicht."""
    from app.web import guard
    guard._BASIC_LOGGED.clear()
    with caplog.at_level("WARNING"):
        guard._basic_lock_log("192.0.2.7", "geheimes-Passwort")
    assert "192.0.2.7" in caplog.text and "geheimes" not in caplog.text
