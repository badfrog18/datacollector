"""API-Tokens (app/apitokens.py), REST-API /api/v1 (app/api_v1.py) und OpenAPI-Doku."""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.web import guard, watch  # noqa: E402
from app import apitokens, auth, store  # noqa: E402


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    auth._FAILS.clear()
    store.db()
    yield tmp_path
    if store._db is not None:
        store._db.close()
    store._db = None


@pytest.fixture()
def env(db, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    admin = auth.create_user({"username": "admin", "pw_hash": auth.hash_pw("geheim123"), "role": "admin"})
    editor = auth.create_user({"username": "bea", "pw_hash": auth.hash_pw("geheim123"), "role": "bearbeiter"})
    viewer = auth.create_user({"username": "bet", "pw_hash": auth.hash_pw("geheim123"), "role": "betrachter"})
    cid = store.create_connection({"name": "SPS", "type": "simulator", "enabled": False, "interval_s": 1,
                                   "measurement": "", "tags": {}, "params": {}})
    v1 = store.create_variable(cid, {"name": "Leistung", "params": {}, "unit": "W"})
    v2 = store.create_variable(cid, {"name": "Zähler", "params": {}, "unit": "kWh"})
    now = time.time()
    monkeypatch.setattr(main.manager, "status", lambda: {cid: {
        "running": True, "state": "verbunden", "error": None, "last_read": now,
        "values": {str(v1): {"value": 1234.5, "error": None, "ts": now}}}})
    return TestClient(main.app), main, {"admin": admin, "editor": editor, "viewer": viewer, "cid": cid, "v1": v1, "v2": v2}


def bearer(t):
    return {"Authorization": f"Bearer {t}"}


def test_create_check_revoke(db):
    uid = auth.create_user({"username": "a", "role": "admin"})
    tok, e = apitokens.create(uid, "n8n", "read", 30)
    assert tok.startswith("dct_") and e["hint"] == tok[-4:] and "token_hash" not in e
    assert tok not in str(store.db().execute("SELECT * FROM api_tokens").fetchall()[0][:])   # nur Hash gespeichert
    u, info = apitokens.check(tok, "1.2.3.4")
    assert u["username"] == "a" and info["scope"] == "read" and info["expires"] > time.time() + 29 * 86400
    assert apitokens.list_tokens()[0]["last_ip"] == "1.2.3.4"
    assert apitokens.check(tok + "x") is None and apitokens.check("falsch") is None
    assert apitokens.revoke(e["id"]) and apitokens.check(tok) is None


def test_expired_disabled_deleted_user(db):
    uid = auth.create_user({"username": "a", "role": "admin"})
    tok, e = apitokens.create(uid, "x")
    store.db().execute("UPDATE api_tokens SET expires=? WHERE id=?", (time.time() - 1, e["id"]))
    assert apitokens.check(tok) is None and apitokens.list_tokens()[0]["expired"]
    tok2, _ = apitokens.create(uid, "y")
    auth.update_user(uid, {"enabled": False})
    assert apitokens.check(tok2) is None
    auth.delete_user(uid)
    assert apitokens.list_tokens() == []                    # ON DELETE CASCADE


def test_validation(db):
    uid = auth.create_user({"username": "a", "role": "admin"})
    for args in [("", "read"), ("x" * 81, "read"), ("ok", "admin")]:
        with pytest.raises(apitokens.TokenError):
            apitokens.create(uid, *args)
    with pytest.raises(apitokens.TokenError):
        apitokens.create(uid, "ok", "read", 0)
    with pytest.raises(apitokens.TokenError):
        apitokens.create(999, "ok")


def test_v1_with_token(env):
    c, _, ids = env
    tok, _ = apitokens.create(ids["editor"], "skript")
    h = bearer(tok)
    r = c.get("/api/v1/info", headers=h)
    assert r.status_code == 200 and r.json()["auth"] == "token" and r.json()["role"] == "bearbeiter"
    r = c.get("/api/v1/connections", headers=h).json()
    assert r[0]["name"] == "SPS" and r[0]["variables"] == 2 and r[0]["running"]
    r = c.get("/api/v1/variables?connection=SPS", headers=h).json()
    assert {v["name"]: v["unit"] for v in r} == {"Leistung": "W", "Zähler": "kWh"}
    r = c.get("/api/v1/values", headers=h).json()
    assert len(r) == 1 and r[0]["value"] == 1234.5 and r[0]["unit"] == "W" and r[0]["time"].endswith("Z")
    assert c.get(f"/api/v1/values?connection={ids['cid']}&variable=Zähler", headers=h).json() == []
    assert c.get(f"/api/v1/values/{ids['v1']}", headers=h).json()["variable"] == "Leistung"
    assert c.get(f"/api/v1/values/{ids['v2']}", headers=h).status_code == 404
    assert c.get("/api/v1/values?connection=Gibtsnicht", headers=h).status_code == 404
    assert c.get("/api/v1/targets", headers=h).json() == []
    assert c.get("/api/v1/history?connection=SPS&variable=Leistung", headers=h).status_code == 404   # keine DB


def test_history_and_consumption(env, monkeypatch):
    c, main, ids = env
    store.create_target({"name": "Influx", "type": "influxdb", "enabled": True, "params": {"url": "http://x", "bucket": "b"}})
    calls = []

    async def fake_hist(tid, conn, meas, fields, s, e, points, agg="mean"):
        calls.append((tid, conn, meas, fields, round(e - s)))
        if agg == "stats":
            return {f: [[int(s * 1000), 1.0, 0.5, 9.0, 4]] for f in fields}, 60
        return {f: [[int(s * 1000), 1.0]] for f in fields}, 60

    async def fake_cons(tid, conn, meas, fields, s, e, period):
        return {f: [[s, s + 86400, 2.5, 10.0, 12.5]] for f in fields}
    monkeypatch.setitem(main.api_v1._ctx, "history", fake_hist)

    async def fake_ext(tid, conn, meas, fields, s, e):
        return {f: {"n": 3, "mean": 2.0, "min": 1.0, "max": 3.0, "min_ms": 0, "max_ms": 5000} for f in fields}
    monkeypatch.setitem(main.api_v1._ctx, "extremes", fake_ext)
    monkeypatch.setitem(main.api_v1._ctx, "consumption", fake_cons)
    tok, _ = apitokens.create(ids["admin"], "x")
    h = bearer(tok)
    r = c.get("/api/v1/history?connection=SPS&variable=Leistung&variable=Zähler&start=-2h", headers=h)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["bucket_s"] == 60 and j["series"]["Leistung"]["unit"] == "W" and len(j["series"]["Zähler"]["points"]) == 1
    assert calls[0][2] == "SPS" and calls[0][4] == 7200 and j["series"]["Leistung"]["stats"] is None
    j = c.get("/api/v1/history?connection=SPS&variable=Leistung&agg=minmax", headers=h).json()
    assert j["series"]["Leistung"]["points"][0][2:] == [0.5, 9.0, 4]
    assert j["series"]["Leistung"]["stats"]["max"] == 9.0 and j["series"]["Leistung"]["stats"]["n"] == 4
    assert c.get("/api/v1/history?connection=SPS&variable=Leistung&agg=x", headers=h).status_code == 422
    r = c.get("/api/v1/summary?connection=SPS&start=-14d", headers=h)
    assert r.status_code == 200 and {v["variable"] for v in r.json()["variables"]} == {"Leistung", "Zähler"}
    assert c.get("/api/v1/summary?connection=Nix", headers=h).status_code == 404
    # Datenbank-Abfragen je Token begrenzt
    from app.mcp_server import _Rate
    monkeypatch.setattr(main.api_v1, "_DB_RATE", _Rate(1))
    assert c.get("/api/v1/history?connection=SPS&variable=Leistung", headers=h).status_code == 200
    r = c.get("/api/v1/summary?connection=SPS", headers=h)
    assert r.status_code == 429 and r.headers.get("retry-after") == "30"
    assert c.get("/api/v1/values", headers=h).status_code == 200            # übrige Endpunkte nicht
    monkeypatch.setattr(main.api_v1, "_DB_RATE", None)
    assert c.get("/api/v1/history?connection=SPS&variable=Nix", headers=h).status_code == 404
    assert c.get("/api/v1/history?connection=SPS&variable=Leistung&start=quatsch", headers=h).status_code == 400
    assert c.get("/api/v1/history?connection=SPS&variable=Leistung&start=-1h&end=-2h", headers=h).status_code == 400
    r = c.get("/api/v1/consumption?connection=SPS&variable=Zähler&period=monat", headers=h).json()
    assert r["series"]["Zähler"]["bars"][0]["consumption"] == 2.5 and r["series"]["Zähler"]["unit"] == "kWh"
    assert c.get("/api/v1/consumption?connection=SPS&variable=Zähler&period=x", headers=h).status_code == 422


def test_parse_time():
    from app.api_v1 import parse_time
    assert parse_time("-24h", 0, now=100000) == 100000 - 86400
    assert parse_time("-30m", 0, now=10000) == 8200
    assert parse_time("1700000000000", 0) == 1700000000
    assert parse_time("2026-01-01T00:00:00Z", 0) == 1767225600
    assert parse_time(None, 5) == 5 and parse_time("now", 0, now=7) == 7


def test_rights(env):
    c, _, ids = env
    tv, _ = apitokens.create(ids["viewer"], "v")
    assert c.get("/api/v1/values", headers=bearer(tv)).status_code == 403          # Betrachter: nur Ansichten
    tr, _ = apitokens.create(ids["admin"], "r", "read")
    tw, _ = apitokens.create(ids["admin"], "w", "write")
    body = {"name": "x", "user_id": ids["admin"]}
    # Lese-Token: keine Änderungen, aber lesende POSTs (Verlauf) und GET der normalen API
    assert c.get("/api/connections", headers=bearer(tr)).status_code == 200
    r = c.post(f"/api/connections/{ids['cid']}/stop", headers=bearer(tr))
    assert r.status_code == 403 and "nur lesend" in r.json()["detail"]
    # Schreib-Token ohne X-DC (kein Browser), Änderung im Protokoll mit Token-Namen
    assert c.post(f"/api/connections/{ids['cid']}/stop", headers=bearer(tw)).status_code == 200
    assert any("Token „w“" in a["username"] for a in auth.list_audit())
    # Tokens/Benutzer nie mit Token verwalten
    assert c.post("/api/tokens", json=body, headers=bearer(tw)).status_code == 403
    assert c.get("/api/users", headers=bearer(tw)).status_code == 403
    # Bearbeiter-Token: Admin-Bereiche gesperrt
    te, _ = apitokens.create(ids["editor"], "e", "write")
    assert c.get("/api/export", headers=bearer(te)).status_code == 403


def test_wrong_tokens_do_not_lock_others(env):
    """Raten ist bei 256 Bit aussichtslos; eine Sperre je Adresse träfe nur die anderen hinter demselben Proxy."""
    c, _, ids = env
    tok, _ = apitokens.create(ids["admin"], "x")
    for _ in range(20):
        assert c.get("/api/v1/info", headers=bearer("dct_falsch")).status_code == 401
    assert c.get("/api/v1/info", headers=bearer(tok)).status_code == 200


def test_token_admin_api(env):
    c, _, ids = env
    r = c.post("/api/login", json={"username": "admin", "password": "geheim123"}, headers={"X-DC": "1"})
    assert r.status_code == 200
    h = {"X-DC": "1"}
    r = c.post("/api/tokens", json={"name": "n8n", "user_id": ids["editor"], "scope": "read", "days": 90}, headers=h)
    assert r.status_code == 200 and r.json()["token"].startswith("dct_")
    tok, tid = r.json()["token"], r.json()["id"]
    lst = c.get("/api/tokens").json()
    assert lst["tokens"][0]["username"] == "bea" and "token" not in lst["tokens"][0] and len(lst["users"]) == 3
    assert c.post("/api/tokens", json={"name": "x", "user_id": ids["editor"], "scope": "root"}, headers=h).status_code == 422
    assert c.delete(f"/api/tokens/{tid}", headers=h).status_code == 200
    assert c.delete(f"/api/tokens/{tid}", headers=h).status_code == 404
    c.cookies.clear()
    assert c.get("/api/v1/info", headers=bearer(tok)).status_code == 401
    # Bearbeiter darf keine Tokens verwalten
    c.post("/api/login", json={"username": "bea", "password": "geheim123"}, headers={"X-DC": "1"})
    assert c.get("/api/tokens").status_code == 403


def test_metrics_with_api_token(env, monkeypatch):
    c, main, ids = env
    monkeypatch.setattr(main.manager, "diagnostics", lambda: [])
    monkeypatch.setattr(main.targets, "diagnostics", lambda: [])
    ta, _ = apitokens.create(ids["editor"], "prom")
    tv, _ = apitokens.create(ids["viewer"], "v")
    assert c.get("/metrics", headers=bearer(ta)).status_code == 200
    assert c.get("/metrics", headers=bearer(tv)).status_code == 401


def test_openapi_and_docs(env):
    c, _, ids = env
    assert c.get("/api/v1/openapi.json").status_code == 401
    assert c.get("/api-docs", follow_redirects=False).status_code == 303          # Anmeldeseite
    tok, _ = apitokens.create(ids["editor"], "x")
    spec = c.get("/api/v1/openapi.json", headers=bearer(tok)).json()
    paths = set(spec["paths"])
    assert {"/api/v1/values", "/api/v1/history", "/api/v1/consumption", "/health", "/metrics"} <= paths
    assert not any(p.startswith("/api/tokens") or p.startswith("/api/users") for p in paths)
    assert spec["components"]["securitySchemes"]["token"]["scheme"] == "bearer"
    assert c.get("/docs", headers=bearer(tok), follow_redirects=False).headers["location"] == "/api-docs"


def test_restore_does_not_revive_revoked(env):
    from app import backup
    _, _, ids = env
    tok, e = apitokens.create(ids["admin"], "alt")
    b = backup.create("manuell")
    apitokens.revoke(e["id"])
    tok2, _ = apitokens.create(ids["admin"], "neu")
    backup.restore(b["name"])
    assert apitokens.check(tok) is None


# ---------- Sicherheitsprüfung v0.24: Tokens und Sicherungen, lesende Tokens, Anfragegröße ----------
def test_token_cannot_reach_backups(env):
    from app import backup
    client, main, ids = env
    name = backup.create("manuell")["name"]
    rd, _ = apitokens.create(ids["admin"], "lesen", "read")
    wr, _ = apitokens.create(ids["admin"], "schreiben", "write")
    for tok in (rd, wr):   # Sicherung enthält alle Passwörter und die Benutzer
        assert client.get(f"/api/backups/{name}", headers=bearer(tok)).status_code == 403
        assert client.get("/api/backups", headers=bearer(tok)).status_code == 200
        assert client.get("/api/backups/remote", headers=bearer(tok)).status_code == 200
    assert client.post("/api/backups/upload", headers=bearer(wr), content=b"x").status_code == 403
    assert client.post(f"/api/backups/{name}/restore", headers=bearer(wr)).status_code == 403
    assert client.put("/api/backups/remote", headers=bearer(wr), json={"type": "smb"}).status_code == 403
    assert client.delete(f"/api/backups/{name}", headers=bearer(wr)).status_code == 403
    assert client.post("/api/backups", headers=bearer(wr)).status_code == 200      # „Jetzt sichern“ bleibt


def test_read_token_cannot_run_tests(env):
    client, main, ids = env
    rd, _ = apitokens.create(ids["admin"], "lesen", "read")
    for path, body in (("/api/connections/diagnose", {"type": "simulator", "params": {}}),
                       (f"/api/connections/{ids['cid']}/diagnose", None),
                       (f"/api/connections/{ids['cid']}/test", None),
                       (f"/api/connections/{ids['cid']}/browse", None),
                       ("/api/targets/test", {"name": "x", "type": "influxdb", "params": {}}),
                       ("/api/notify/test", {"name": "x", "type": "apprise", "params": {"url": "json://127.0.0.1"}}),
                       ("/api/backups/remote/test", {"type": "smb"})):
        r = client.post(path, headers=bearer(rd), json=body)
        assert r.status_code == 403, path
    # wirklich nur lesende POSTs gehen weiter (hier: unbekannte Datenbank -> 404, nicht 403)
    r = client.post("/api/history", headers=bearer(rd), json={"target": 99, "connection": "SPS", "measurement": "SPS",
                                                               "fields": ["Leistung"], "start": 0, "end": 10})
    assert r.status_code == 404


def test_request_size_limits(env):
    client, main, ids = env
    big = "x" * (guard.MAX_PUBLIC_BODY + 1)
    assert client.post("/api/login", json={"username": "admin", "password": big}).status_code == 413
    assert client.post("/api/setup", json={"code": big, "username": "a", "password": "b"}).status_code == 413
    r = client.post("/api/login", content=iter([b'{"username":"admin",', b'"password":"geheim123"}']),
                    headers={"Content-Type": "application/json"})     # ohne Content-Length (chunked)
    assert r.status_code == 411
    assert client.post("/api/login", json={"username": "admin", "password": "geheim123"}).status_code == 200
    assert client.post("/api/import", headers={"X-DC": "1", "Content-Length": str(guard.MAX_BODY + 1)},
                       content=b"{}").status_code in (400, 413)


def test_app_cookie(env):
    """Android-App: Token als Cookie dc_app (WebView). Browser-Regeln: Änderungen nur mit X-DC und passendem Origin."""
    c, _, ids = env
    tv, _ = apitokens.create(ids["viewer"], "handy", "read")
    c.cookies.set("dc_app", tv)
    assert c.get("/dashboard", follow_redirects=False).status_code == 200
    assert c.get("/api/dashboards").status_code == 200
    assert c.get("/api/me").json()["role"] == "betrachter"
    assert c.get("/api/v1/values").status_code == 403                 # Betrachter: keine API
    assert c.get("/api/connections").status_code == 403
    c.cookies.clear()
    c.cookies.set("dc_app", "dct_falsch")
    assert c.get("/api/dashboards").status_code == 401
    r = c.get("/dashboard", follow_redirects=False)
    assert r.status_code == 303 and "/login" in r.headers["location"]
    # Schreib-Token als Cookie: ohne X-DC abgelehnt (Cookie kommt automatisch mit -> CSRF-Schutz bleibt)
    c.cookies.clear()
    tw, _ = apitokens.create(ids["admin"], "handy-admin", "write")
    c.cookies.set("dc_app", tw)
    assert c.post(f"/api/connections/{ids['cid']}/stop").status_code == 403
    assert c.post(f"/api/connections/{ids['cid']}/stop", headers={"X-DC": "1", "Origin": "http://evil.example"}).status_code == 403
    assert c.post(f"/api/connections/{ids['cid']}/stop", headers={"X-DC": "1"}).status_code == 200
    assert c.get("/api/tokens").status_code == 403                    # TOKEN_DENY gilt auch für das Cookie
    # Lese-Token als Cookie: auch mit X-DC keine Änderung
    c.cookies.clear()
    tr, _ = apitokens.create(ids["admin"], "handy-r", "read")
    c.cookies.set("dc_app", tr)
    assert c.post(f"/api/connections/{ids['cid']}/stop", headers={"X-DC": "1"}).status_code == 403


def test_v1_alarms(env, monkeypatch):
    c, main, ids = env
    from app import alarms as alarms_mod
    rule = alarms_mod.clean_rule({"name": "Leistung hoch", "vid": ids["v1"], "op": ">", "limit": 1000})
    alarms_mod.save_rules([rule])
    t0 = time.time() - 300
    monkeypatch.setattr(watch.monitor, "alarm_snapshot",
                        lambda: {rule["id"]: {"status": "Alarm", "value": 1234.5, "since_min": 5, "came": t0}})
    monkeypatch.setattr(watch.monitor, "snapshot", lambda: {"disturbed": {f"c{ids['cid']}": 2.0}, "alerted": [], "last_send": None})
    monkeypatch.setattr(watch, "_monitor_states", lambda: {f"c{ids['cid']}": ("Verbindung „SPS“", True, "Timeout password=geheim")})
    tok, _ = apitokens.create(ids["editor"], "handy")
    r = c.get("/api/v1/alarms", headers=bearer(tok))
    assert r.status_code == 200
    a = {x["kind"]: x for x in r.json()["alarms"]}
    assert a["limit"]["key"] == f"limit:{rule['id']}" and a["limit"]["unit"] == "W" and a["limit"]["since"] == t0
    assert a["limit"]["connection"] == "SPS" and a["limit"]["variable"] == "Leistung" and "1000" in a["limit"]["detail"]
    assert a["fault"]["name"] == "Verbindung „SPS“" and "geheim" not in a["fault"]["detail"]
    tv, _ = apitokens.create(ids["viewer"], "v")
    assert c.get("/api/v1/alarms", headers=bearer(tv)).status_code == 403
