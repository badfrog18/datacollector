"""Auslastung der Datenbanken (app/usage.py, Target.size()). Echte Datenbanken wie in tests/test_retention.py über
DC_TEST_INFLUX, DC_TEST_POSTGRES, DC_TEST_TIMESCALE, DC_TEST_MARIADB, DC_TEST_MSSQL (JSON-Parameter)."""
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.web import notifications, watch  # noqa: E402
from app import api_v1, health, store, usage  # noqa: E402
from app import targets as T  # noqa: E402

MB = 1048576


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    monkeypatch.setattr(usage, "_state", {})
    store.db()
    yield tmp_path
    if store._db is not None:
        store._db.close()
    store._db = None


def mk(typ="sqlite", **params):
    tid = store.create_target({"name": "DB", "type": typ, "enabled": True, "params": params})
    return store.get_target(tid)


def fake(monkeypatch, fn):
    monkeypatch.setattr(T.TARGET_TYPES["sqlite"], "size", lambda self: fn())


def test_growth():
    day = 86400
    assert usage.growth_per_day([[0, 0], [3600, 5], [7200, 9]]) is None          # zu kurz
    assert usage.growth_per_day([[0, 100], [day / 2, 150], [day, 200]]) == pytest.approx(100)
    assert usage.growth_per_day([[0, 200], [day, 200], [2 * day, 200]]) == 0


def test_sqlite_size(db):
    t = mk(file="m.db", max_mb=100)
    usage.measure(t)                                    # Datei gibt es noch nicht: 0, wird nicht angelegt
    u = usage.info(t)
    assert u["size_bytes"] == 0 and u["error"] is None and not (db / "m.db").exists()
    tgt = T.TARGET_TYPES["sqlite"](t["params"])
    tgt.write([{"measurement": "m", "tags": {"connection": "c"}, "fields": {"f": i}, "ts_ms": i * 1000}
               for i in range(5000)])
    s = tgt.size()
    tgt.close()
    assert 50_000 < s["used"] < MB and s["limit"] == 100 * MB and s["limit_kind"] == "max_size"
    unlimited = T.TARGET_TYPES["sqlite"]({"file": "m.db", "max_mb": 0}).size()
    assert unlimited["limit_kind"] == "disk" and unlimited["limit"] > unlimited["used"]


def test_forecast_and_persistence(db, monkeypatch):
    t = mk(file="m.db")
    now = time.time()
    clock = [now - 2 * 86400]
    monkeypatch.setattr(usage.time, "time", lambda: clock[0])
    size = [100 * MB]
    fake(monkeypatch, lambda: {"used": size[0], "limit": 1000 * MB, "limit_kind": "max_size"})
    for _ in range(49):                                  # 1 MB je Stunde
        usage.measure(t)
        clock[0] += 3600
        size[0] += MB
    u = usage.info(t)
    assert u["growth_bytes_day"] == pytest.approx(24 * MB, rel=0.01)
    assert u["full_in_days"] == pytest.approx((1000 - 148) / 24, abs=0.2) and u["size_pct"] == 14.8
    usage._state.clear()                                 # Neustart: Messpunkte bleiben
    usage.measure(t)
    assert usage.info(t)["growth_bytes_day"] is not None
    other = {**t, "params": {"file": "neu.db"}}          # andere Datei: Aufzeichnung beginnt neu
    usage.measure(other)
    assert usage.info(other)["growth_bytes_day"] is None
    usage.forget(t["id"])
    assert store.get_setting(usage._key(t["id"])) is None


def test_shrinking_has_no_forecast(db, monkeypatch):
    t = mk(file="m.db")
    now = int(time.time())
    fake(monkeypatch, lambda: {"used": 10, "limit": 1000})
    store.set_setting(usage._key(t["id"]), {"loc": usage._loc(t), "samples": [[now - 200000 + i * 50000, 100 - i] for i in range(4)]})
    usage.measure(t)
    u = usage.info(t)
    assert u["growth_bytes_day"] < 0 and u["full_in_days"] is None


def test_errors_are_harmless(db, monkeypatch):
    t = mk(file="m.db")
    fake(monkeypatch, lambda: {"used": 5 * MB})
    usage.measure(t)

    def no():
        raise T.SizeUnavailable(T.NO_SIZE_RIGHT)
    fake(monkeypatch, no)
    usage.measure(t)
    u = usage.info(t)
    assert u["error"] == T.NO_SIZE_RIGHT and u["size_bytes"] == 5 * MB   # letzter Wert bleibt stehen
    assert usage._state[t["id"]]["next"] > time.time() + 3000            # erst in einer Stunde wieder

    def boom():
        raise RuntimeError("password=geheim123 falsch\nzweite Zeile")
    fake(monkeypatch, boom)
    usage.measure(t)
    assert "geheim123" not in usage.info(t)["error"] and "zweite" not in usage.info(t)["error"]
    assert health._target_status({"ok": True, "usage": usage.info(t)}) == ("ok", "")


def test_due_skips_failing_target(db, monkeypatch):
    class W:
        status = {"ok": True}
    t = mk(file="m.db")
    monkeypatch.setitem(T.targets.workers, t["id"], W())
    assert usage._due(t, time.time())
    W.status = {"ok": False}
    assert not usage._due(t, time.time())
    assert not usage._due({**t, "enabled": False}, time.time())


def test_worker_load(db, monkeypatch):
    t = mk(file="m.db")
    monkeypatch.setattr(T.TARGET_TYPES["sqlite"], "write", lambda self, r: time.sleep(0.05))
    w = T.TargetWorker(t)
    try:
        w.add([{"measurement": "m", "tags": {}, "fields": {"f": 1}, "ts_ms": 1}])
        w.flush()
        d = w.diag()
        assert d["write_ms"] >= 45 and d["write_ms_max"] >= d["write_ms_avg"] and 0 < d["busy_pct"] < 5
    finally:
        w.stop()
        w.thread.join(5)


def test_outputs(db, monkeypatch):
    t = mk(file="m.db", max_mb=100)
    off = store.create_target({"name": "Aus", "type": "sqlite", "enabled": False, "params": {"file": "x.db"}})
    usage.measure(t)
    from app import main
    d = main.targets.diagnostics()
    txt = health.metrics("1", [], d, {})
    assert f'datacollector_target_size_limit_bytes{{id="{t["id"]}",name="DB",type="sqlite"}} {100 * MB}' in txt
    assert "datacollector_target_busy_ratio" in txt
    r = {x.id: x for x in api_v1.targets_list()}
    assert r[t["id"]].usage.limit_bytes == 100 * MB and r[t["id"]].usage.busy_pct == 0
    assert r[off].usage is None


@pytest.mark.parametrize("files,edition,version,want", [
    ([(1024, -1, 336)], 4, "16.0.1", (10 * 1024 ** 3, "edition")),
    ([(1024, -1, 336)], 4, "17.0.1", (50 * 1024 ** 3, "edition")),
    ([(1024, -1, 336)], 3, "16.0.1", None),
    ([(1024, 12800, 336)], 4, "16.0.1", (100 * MB, "files")),
    ([(1024, 12800, 336), (1024, -1, 1)], 3, "16.0.1", None),
    ([(1024, -1, None)], 4, "16.0.1", T.SizeUnavailable),
])
def test_mssql_limits(files, edition, version, want):
    class Cur:
        def execute(self, sql):
            pass

        def fetchall(self):
            return files

        def fetchone(self):
            return edition, version
    t = T.MssqlTarget({})
    if want is T.SizeUnavailable:
        with pytest.raises(T.SizeUnavailable):
            t._size(Cur())
        return
    s = t._size(Cur())
    assert s["used"] == sum(f[2] for f in files) * 8192
    assert ((s["limit"], s["limit_kind"]) if want else s.get("limit")) == want


@pytest.mark.parametrize("typ,env", [("influxdb", "DC_TEST_INFLUX"), ("postgres", "DC_TEST_POSTGRES"),
                                     ("timescaledb", "DC_TEST_TIMESCALE"),
                                     ("mariadb", "DC_TEST_MARIADB"), ("mssql", "DC_TEST_MSSQL")])
def test_real_size(typ, env):
    if not os.environ.get(env):
        pytest.skip(f"{env} nicht gesetzt")
    t = T.TARGET_TYPES[typ]({"table": "usage_test", **json.loads(os.environ[env])})
    try:
        t.write([{"measurement": "m", "tags": {"connection": "c"}, "fields": {"f": 1.0}, "ts_ms": int(time.time() * 1000)}])
        s = t.size()
        assert s["used"] >= 0 and (typ == "influxdb" or s["used"] > 0)
        print(typ, s)
    finally:
        t.close()


# ---------------------------------------------------------------- InfluxDB: /metrics mit Grenzen
@pytest.fixture()
def influx():
    """Nachgebaute InfluxDB; metrics(handler) schreibt die Antwort auf /metrics."""
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        metrics = None

        def do_GET(self):
            self.send_response(200)
            if self.path.startswith("/api/v2/buckets"):
                b = json.dumps({"buckets": [{"id": "abc", "name": "b", "retentionRules": []}]}).encode()
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
                return
            self.end_headers()
            try:
                type(self).metrics(self.wfile)
            except OSError:
                pass

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    t = T.TARGET_TYPES["influxdb"]({"url": f"http://127.0.0.1:{srv.server_port}", "token": "t", "org": "o", "bucket": "b"})
    t.read_timeout_s = 2
    yield H, t
    t.close()
    srv.shutdown()
    srv.server_close()


def test_influx_size(influx):
    H, t = influx

    def ok(w):
        w.write(b'# HELP x\nstorage_shard_disk_size{bucket="abc",id="1"} 1000\nstorage_shard_disk_size{buck')
        w.flush()
        time.sleep(0.1)
        w.write(b'et="abc",id="2"} 2.5e+03\nstorage_shard_disk_size{bucket="xyz",id="3"} 7\n' + b"go_x 1\n" * 50_000)
        w.write(b'storage_shard_disk_size{bucket="abc",id="4"} 5')   # letzte Zeile ohne Umbruch
    H.metrics = ok
    assert t.size() == {"used": 3505}


def test_influx_size_endless_answers(influx, monkeypatch):
    H, t = influx

    def no_newline(w):
        while True:
            w.write(b"x" * 65536)

    def trickle(w):
        while True:
            w.write(b"x")
            w.flush()
            time.sleep(0.05)

    def many_lines(w):
        while True:
            w.write(b"go_x 1\n" * 10_000)
    monkeypatch.setattr(T, "METRICS_MAX", 5 * MB)
    for fn, err in ((no_newline, ValueError), (trickle, TimeoutError), (many_lines, ValueError)):
        H.metrics = fn
        t0 = time.monotonic()
        with pytest.raises(err):
            t.size()
        assert time.monotonic() - t0 < 4, fn.__name__


# ---------------------------------------------------------------- Benachrichtigung „fast voll“
def _u(pct, kind="edition", days=11.2):
    return {"size_pct": pct, "limit_kind": kind, "size_bytes": int(pct / 100 * 10 * 1024 ** 3),
            "limit_bytes": 10 * 1024 ** 3, "full_in_days": days}


def test_full_state():
    s = usage.full_state("DB", _u(94), 90, False)
    assert s[1] and s[3]["body"].splitlines() == ["Datenbank „DB“ ist zu 94 % belegt (9.4 von 10.0 GB).",
                                                  "Voll in ca. 11 Tagen", usage.FULL["edition"]]
    assert not usage.full_state("DB", _u(89), 90, False)[1]
    assert usage.full_state("DB", _u(89), 90, True)[1] and not usage.full_state("DB", _u(87.9), 90, True)[1]
    assert usage.full_state("DB", _u(99), 0, False) is None                  # aus
    assert usage.full_state("DB", _u(99, "max_size"), 90, False) is None     # löscht planmäßig die ältesten Werte
    assert usage.full_state("DB", None, 90, False) is None
    assert usage.full_state("DB", {**_u(1), "size_pct": None}, 90, False) is None


def test_full_notification(db, monkeypatch):
    from app import main, notify
    t = mk(file="m.db")
    u = _u(95)
    monkeypatch.setattr(usage, "info", lambda _t: u)
    monkeypatch.setattr(main.manager, "status", lambda: {})
    mon = notify.Monitor(watch._monitor_states)
    monkeypatch.setattr(watch, "monitor", mon)
    sent = []
    monkeypatch.setattr(notify, "send", lambda ch, title, body, **k: sent.append((title, body)) or {})
    notify.save_cfg({**notify.DEFAULTS, "delay_min": 0, "channels": [{"id": "x", "name": "x", "type": "ntfy", "params": {}}]})
    mon.check()
    mon.check()
    assert len(sent) == 1 and sent[0][0] == "⚠️ Datencollector: Datenbank „DB“ fast voll" and "gestört" not in sent[0][1]
    feed = [x for x in watch.alarm_feed() if x["key"] == f"fault:s{t['id']}"]
    assert feed and "95 %" in feed[0]["detail"] and feed[0]["name"] == "Speicherplatz für „DB“"
    u.update(_u(50))
    mon.check()
    assert len(sent) == 2 and sent[1][0].endswith("hat wieder Platz") and "50 %" in sent[1][1]
    # andere Störungen behalten ihre Texte
    monkeypatch.setattr(mon, "get_states", lambda: {"t1": ("Datenbank „A“", True, "weg")})
    mon.check()
    assert sent[2][0] == "⚠️ Datencollector: Datenbank „A“ gestört"


def test_full_texts_translated():
    from app import i18n
    s = usage.full_state("DB", _u(94), 90, False)
    for lang in ("en", "fr", "es", "it", "nl", "pl", "cs"):
        for text in (f"⚠️ Datencollector: {s[3]['title']}", s[3]["body"] + "\nRechner: srv",
                     f"✅ Datencollector: {s[3]['ok_title']}", s[3]["ok_body"] + "\nRechner: srv"):
            out = i18n.tr(text, lang)
            assert out.count("\n") == text.count("\n"), out
            for a, b in zip(text.split("\n"), out.split("\n")):
                assert a != b and "DB" in b or "DB" not in a and a != b, (lang, a, b)
        assert "94 %" in i18n.tr(s[3]["body"], lang)


def test_settings_keep_threshold(db):
    from app import notify
    notifications.put_notify_settings(notifications.NotifySettings(db_warn_pct=75))
    notifications.put_notify_settings(notifications.NotifySettings(delay_min=3))   # älterer Client ohne das Feld
    assert notify.get_cfg()["db_warn_pct"] == 75 and notify.get_cfg()["delay_min"] == 3
