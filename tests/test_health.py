"""Health-Endpunkt und Prometheus-Metriken (app/health.py, /health, /metrics, /api/monitoring)."""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import health, store  # noqa: E402

SYS = {"uptime_s": 10, "runtime": "docker", "threads": 5, "disk_free_mb": 5000, "disk_total_mb": 10000}


def conn(i=1, state="verbunden", running=True, vars_err=0, **kw):
    return {"id": i, "name": f"SPS {i}", "type": "s7plus", "running": running, "state": state, "error": None,
            "interval_s": 1, "cycles": 3, "last_read": 1700000000.0, "read_ms": 12.5, "read_ms_avg": 10.0,
            "read_ms_max": 20.0, "connected_since": None, "reconnects": 1, "vars": 4, "vars_err": vars_err,
            "errors": [], **kw}


def tgt(i=1, ok=True, enabled=1, pct=0, **kw):
    return {"id": i, "name": f"Influx {i}", "type": "influxdb", "enabled": enabled, "ok": ok, "written": 100,
            "dropped": 0, "buffered": 0, "buffer_mb": 0.0, "buffer_pct": pct, "last_error": "secret-host:8086 refused",
            "last_write": 1700000000.0, "rate_out_min": 60.0, "rate_in_min": 60.0, "errors": [], **kw}


def test_ok():
    assert health.evaluate([conn()], [tgt()], SYS)["status"] == "ok"


def test_stopped_and_disabled_ignored():
    h = health.evaluate([conn(state="gestoppt", running=False)], [tgt(ok=False, enabled=0)], SYS)
    assert h["status"] == "ok" and h["components"] == []


def test_degraded():
    assert health.evaluate([conn(), conn(2, state="fehler")], [tgt()], SYS)["status"] == "degraded"
    assert health.evaluate([conn(vars_err=1)], [tgt()], SYS)["status"] == "degraded"
    assert health.evaluate([conn()], [tgt(pct=85)], SYS)["status"] == "degraded"
    assert health.evaluate([conn()], [tgt()], {**SYS, "disk_free_mb": 50})["status"] == "degraded"


def test_fail():
    assert health.evaluate([conn()], [tgt(ok=False)], SYS)["status"] == "fail"
    assert health.evaluate([conn(state="fehler")], [tgt()], SYS)["status"] == "fail"
    # eine von zwei Datenbanken weg = degraded
    assert health.evaluate([conn()], [tgt(ok=False), tgt(2)], SYS)["status"] == "degraded"


def test_no_error_texts():
    h = health.evaluate([conn(state="fehler", error="Verbindung: 10.0.0.5 password=x")], [tgt(ok=False)], SYS)
    s = repr(h)
    assert "10.0.0.5" not in s and "secret-host" not in s and "password" not in s


def test_metrics_format():
    txt = health.metrics("1.2.3", [conn(), conn(2, name='Hal"le\\1\nx', running=False)], [tgt()], SYS)
    assert 'datacollector_info{version="1.2.3",runtime="docker"} 1' in txt
    assert "datacollector_health_status 0" in txt
    assert 'name="Hal\\"le\\\\1\\nx"' in txt
    assert 'datacollector_connection_read_duration_seconds{id="1",name="SPS 1",type="s7plus",stat="last"} 0.0125' in txt
    assert "secret-host" not in txt
    sample = re.compile(r'^[a-z_]+(\{([a-z_]+="([^"\\]|\\.)*",?)*\})? -?[0-9.e+-]+$')
    names = set()
    for line in txt.strip().split("\n"):
        if line.startswith("# TYPE"):
            assert line.split()[2] not in names, "TYPE doppelt"
            names.add(line.split()[2])
        elif not line.startswith("#"):
            assert sample.match(line), line


def test_token(db):
    assert not health.token_ok("x")
    t = health.new_token()
    assert health.token_ok(t) and not health.token_ok(t + "x") and not health.token_ok("")
    assert t not in repr(store.get_setting("monitoring"))
    assert health.public_settings()["token_hint"] == t[-4:]
    health.delete_token()
    assert not health.token_ok(t)


def test_env_token(db, monkeypatch):
    monkeypatch.setenv(health.ENV_TOKEN, "aus-der-umgebung-123")
    assert health.token_ok("aus-der-umgebung-123")


def test_bearer():
    assert health.bearer("Bearer abc ") == "abc"
    assert health.bearer("bearer abc") == "abc"
    assert health.bearer("Basic abc") == ""


# ---------- HTTP ----------
@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    monkeypatch.delenv(health.ENV_TOKEN, raising=False)
    store.db()
    yield tmp_path
    if store._db is not None:
        store._db.close()
    store._db = None


@pytest.fixture()
def client(db, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    monkeypatch.setattr(main.manager, "diagnostics", lambda: [conn()])
    monkeypatch.setattr(main.targets, "diagnostics", lambda: [tgt()])
    return TestClient(main.app), main


def test_http_health_public(client):
    c, _ = client
    r = c.get("/health")
    assert r.status_code == 200 and r.json() == {"ok": True, "status": "ok"}
    assert r.headers["cache-control"] == "no-store"
    assert c.get("/health?details=1").status_code == 401
    assert c.get("/metrics").status_code == 401


def test_http_health_fail_503(client, monkeypatch):
    c, main = client
    monkeypatch.setattr(main.targets, "diagnostics", lambda: [tgt(ok=False)])
    r = c.get("/health")
    assert r.status_code == 503 and r.json()["status"] == "fail"


def test_http_token(client):
    c, _ = client
    t = health.new_token()
    h = {"Authorization": f"Bearer {t}"}
    r = c.get("/health?details=1", headers=h)
    assert r.status_code == 200 and r.json()["components"][0]["name"] == "SPS 1"
    r = c.get("/metrics", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert "datacollector_target_up" in r.text
    assert c.get("/metrics", headers={"Authorization": "Bearer falsch"}).status_code == 401


def test_http_open(client):
    c, _ = client
    health.set_access("open")
    assert c.get("/metrics").status_code == 200
    assert c.get("/health?details=1").status_code == 200


def test_http_monitoring_api_needs_login(client):
    c, _ = client
    assert c.get("/api/monitoring").status_code == 401
    assert c.post("/api/monitoring/token", headers={"X-DC": "1"}).status_code == 401
