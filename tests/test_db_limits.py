"""Grenzen für Datenbank-Leseabfragen (app/web/dbquery.py run), Zeitgrenze PostgreSQL, Sofort-Sichern (store.durable)."""
import asyncio
import json
import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.web import dbquery  # noqa: E402
from app import apitokens, auth, store  # noqa: E402


class _T:
    deadline = None


def _run(coro):
    return asyncio.run(coro)


def test_db_run_limits(monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setattr(dbquery, "DB_WAIT_S", 0.2)
    monkeypatch.setattr(dbquery, "_db_busy", {"_total": 0})

    async def call(key, deadline, fn):
        dbquery._db_req.set((key, deadline))
        return await dbquery.run(_T(), fn)
    # normal: läuft, Zähler wieder bei 0
    assert _run(call("a:1", time.monotonic() + 60, lambda: 42)) == 42
    assert dbquery._db_busy == {"_total": 0}
    # je Benutzer voll -> nach kurzer Wartezeit 429, andere Benutzer gehen weiter
    dbquery._db_busy.update({"_total": dbquery.DB_MAX_USER, "a:1": dbquery.DB_MAX_USER})
    with pytest.raises(HTTPException) as e:
        _run(call("a:1", time.monotonic() + 60, lambda: 1))
    assert e.value.status_code == 429
    assert _run(call("b:2", time.monotonic() + 60, lambda: 7)) == 7
    # insgesamt voll -> auch andere warten
    dbquery._db_busy.update({"_total": dbquery.DB_MAX_TOTAL})
    with pytest.raises(HTTPException):
        _run(call("c:3", time.monotonic() + 60, lambda: 1))
    dbquery._db_busy.clear()
    dbquery._db_busy["_total"] = 0
    # Gesamtfrist überschritten -> 504
    with pytest.raises(TimeoutError) as e:
        _run(call("a:1", time.monotonic() - 1, lambda: 1))
    assert dbquery.http_error(e.value).status_code == 504
    # Frist wird an das Ziel weitergereicht (Einzelabfragen prüfen sie zwischen den Schritten)
    t = _T()

    dl = time.monotonic() + 30

    async def call2():
        dbquery._db_req.set(("a:1", dl))
        return await dbquery.run(t, lambda: t.deadline)
    assert _run(call2()) == dl


def test_db_run_wait_then_go(monkeypatch):
    """Ist ein Platz nur kurz belegt, wird gewartet statt sofort 429."""
    monkeypatch.setattr(dbquery, "DB_WAIT_S", 5)
    monkeypatch.setattr(dbquery, "_db_busy", {"_total": dbquery.DB_MAX_TOTAL})

    async def go():
        dbquery._db_req.set(("x:1", time.monotonic() + 60))

        async def free():
            await asyncio.sleep(0.2)
            dbquery._db_busy["_total"] -= 1
        asyncio.get_running_loop().create_task(free())
        return await dbquery.run(_T(), lambda: "ok")
    assert _run(go()) == "ok"


def test_target_deadline():
    from app.targets import Target
    t = Target({})
    t.check_deadline()
    t.deadline = time.monotonic() - 1
    with pytest.raises(TimeoutError):
        t.check_deadline()


def test_durable_after_security_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    calls = []
    real = store.durable
    monkeypatch.setattr(store, "durable", lambda: (calls.append(1), real()))
    uid = auth.create_user({"username": "x", "pw_hash": auth.hash_pw("geheim123"), "role": "admin"})
    tok, info = apitokens.create(uid, "t")
    n = len(calls)
    apitokens.revoke(info["id"])
    auth.update_user(uid, {"enabled": False})
    auth.update_user(uid, {"pw_hash": auth.hash_pw("anders123")})
    auth.update_user(uid, {"last_login": time.time()})       # kein Sicherheitsbezug: kein Checkpoint
    auth.delete_user(uid)
    assert len(calls) - n == 4
    assert store.db().execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    store._db.close()
    store._db = None


def test_postgres_read_timeout():
    raw = os.environ.get("DC_TEST_POSTGRES")
    if not raw:
        pytest.skip("DC_TEST_POSTGRES nicht gesetzt")
    from app.targets import LAYOUT_ROWS, SPLIT_ONE, TARGET_TYPES
    params = {**json.loads(raw), "split": SPLIT_ONE, "table": "hq_lock", "layout": LAYOUT_ROWS}
    tgt = TARGET_TYPES["postgres"](params)
    tgt.write([{"measurement": "m", "tags": {"connection": "C"}, "fields": {"x": 1.0}, "ts_ms": int(time.time() * 1000)}])
    tgt.close()
    import psycopg
    p = json.loads(raw)
    lock = psycopg.connect(host=p["host"], port=p.get("port") or 5432, dbname=p["database"], user=p["user"], password=p.get("password", ""))
    lock.execute("LOCK TABLE hq_lock IN ACCESS EXCLUSIVE MODE")     # Transaktion bleibt offen
    try:
        r = TARGET_TYPES["postgres"](params)
        r.read_timeout_s = 1
        t0 = time.time()
        with pytest.raises(Exception) as e:
            r.history("m", "C", ["x"], time.time() - 3600, time.time(), 60)
        assert time.time() - t0 < 10 and "timeout" in str(e.value).lower(), e.value
        r.close()
    finally:
        lock.rollback()
        lock.execute("DROP TABLE IF EXISTS hq_lock")
        lock.commit()
        lock.close()


def test_limits_reach_requests(tmp_path, monkeypatch):
    """Über HTTP: Frist und Schlüssel je Token kommen bei der Abfrage an; Slots werden wieder frei."""
    from fastapi.testclient import TestClient
    from app import main
    from app.plugins import load_plugins
    from app.targets import TARGET_TYPES
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    auth._FAILS.clear()
    load_plugins()
    uid = auth.create_user({"username": "a", "pw_hash": auth.hash_pw("geheim123"), "role": "admin"})
    cid = store.create_connection({"name": "SPS", "type": "simulator", "params": {}})
    store.create_variable(cid, {"name": "P", "params": {}})
    store.create_target({"name": "I", "type": "influxdb", "enabled": True, "params": {"url": "http://x", "bucket": "b"}})
    tok, info = apitokens.create(uid, "t", "read")
    seen = []

    def fake(self, meas, conn, fields, s, e, b, agg="mean"):
        seen.append((self.deadline, dict(dbquery._db_busy)))
        return {f: [] for f in fields}
    monkeypatch.setattr(TARGET_TYPES["influxdb"], "history", fake)
    c = TestClient(main.app)
    r = c.get("/api/v1/history?connection=SPS&variable=P", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200, r.text
    dl, busy = seen[0]
    assert dl is not None and 50 < dl - time.monotonic() <= 60
    assert busy["_total"] == 1 and busy.get(f"a:{info['id']}") == 1
    assert dbquery._db_busy == {"_total": 0}
    store._db.close()
    store._db = None
