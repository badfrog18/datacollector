"""InfluxDB 3.x als Schreibziel (app/influx3.py).

Der erste Teil läuft gegen einen nachgebauten Server, der zweite gegen eine echte InfluxDB 3 per Umgebungsvariable:
  DC_TEST_INFLUX3='{"url":"http://127.0.0.1:8181","database":"dc","token":"apiv3_..."}'
Achtung: löscht dort die Tabellen i3_*.
"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import influx3, retention  # noqa: E402
from app.targets import TARGET_TYPES, DataRejected  # noqa: E402

P = {"url": "http://x:8181", "database": "dc", "token": "t"}


def rec(fields, ts=1000, meas="m", conn="A", **kw):
    return {"measurement": meas, "tags": {"connection": conn, **kw.pop("tags", {})}, "fields": fields, "ts_ms": ts, **kw}


@pytest.fixture
def srv():
    """Nachgebaute InfluxDB 3: reply(handler, pfad, daten) -> (Status, Antwort)."""
    class H(BaseHTTPRequestHandler):
        reply = None
        calls = []

        def _do(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            u = urlsplit(self.path)
            H.calls.append((u.path, parse_qs(u.query), body, dict(self.headers)))
            code, out = H.reply(u.path, body)
            out = out.encode() if isinstance(out, str) else json.dumps(out).encode()
            self.send_response(code)
            for k, v in getattr(H, "extra", {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(0 if code == 204 else len(out)))
            self.end_headers()
            if code != 204:
                self.wfile.write(out)
        do_GET = do_POST = _do

        def log_message(self, *a):
            pass
    H.calls = []
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    influx3._SPANS.clear()
    t = influx3.Influx3Target({**P, "url": f"http://127.0.0.1:{s.server_port}/"})
    yield H, t
    t.close()
    s.shutdown()
    s.server_close()


# ------------------------------------------------------------------ Einstellungen
def test_validate():
    v = influx3.Influx3Target.validate
    v(P)
    v({**P, "keep_days": "365"})
    for bad in ({"url": "192.168.1.5:8181"}, {"url": "ftp://x"}, {"database": "a b"}, {"database": "_x"}, {"database": "ä"},
                {"keep_days": -1}, {"keep_days": 1.5}, {"keep_days": "x"}, {"ret_enabled": True}):
        with pytest.raises(ValueError):
            v({**P, **bad})


def test_registriert_ohne_verdichtung():
    keys = list(TARGET_TYPES)
    assert keys.index("influxdb3") == keys.index("influxdb") + 1
    assert not any(f.key.startswith("ret_") for f in TARGET_TYPES["influxdb3"].fields)
    with pytest.raises(retention.RetentionError):
        retention.backend({"id": 1, "type": "influxdb3", "params": P})


# ------------------------------------------------------------------ Line Protocol
def test_lines():
    t = influx3.Influx3Target(P)
    out = t._lines([rec({"a b": 1}, meas="Halle 1,x", conn="C:\\"), rec({"An": True}, meas="Halle 1,x", conn="C:\\"),
                    rec({"T": 'x"\\\ny'}), rec({"n": float("nan"), "i": float("inf"), "z": None}),
                    rec({"v": 2}, meas="#1", tags={"leer": "", "raum": "K=1"}, unit="W")])
    assert [(h, dict(f), ts, n) for h, f, ts, n in out] == [
        ("Halle\\ 1\\,x,connection=C:/", {"a\\ b": "1.0", "An": "true"}, "1000", [0, 1]),
        ("m,connection=A", {"T": '"x\\"\\\\\ny"'}, "1000", [2]),
        ("_1,connection=A,raum=K\\=1", {"v": "2.0"}, "1000", [4])]
    t = influx3.Influx3Target({**P, "unit_tag": True})
    assert t._lines([rec({"v": 2}, unit="W")])[0][0] == "m,connection=A,unit=W"


# ------------------------------------------------------------------ Schreiben
def test_antwort_ohne_ende_wird_begrenzt(srv, monkeypatch):
    """Schreiben, Anlegen und Ping dürfen eine endlose Antwort weder in den Speicher lesen noch ewig warten."""
    H, t = srv
    call = influx3.Influx3Target._call
    monkeypatch.setattr(influx3, "ANSWER_MAX", 1_000_000)
    monkeypatch.setattr(influx3.Influx3Target, "_call", lambda self, m, p, timeout=30, **kw: call(self, m, p, 0.5, **kw))

    def endless(chunk, pause):
        def _do(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(200)
            self.end_headers()
            try:
                while True:
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    time.sleep(pause)
            except OSError:
                pass
        return _do
    for chunk, pause, err in ((b"x" * 65536, 0, ValueError), (b"x", 0.05, TimeoutError)):
        monkeypatch.setattr(H, "do_POST", endless(chunk, pause))
        monkeypatch.setattr(H, "do_GET", endless(chunk, pause))
        for params, fn in (({}, lambda: t.write([rec({"v": 1})])), ({"keep_days": 5}, lambda: t.write([rec({"v": 1})])),
                           ({}, t.test)):
            t.params = {**P, "url": t.params["url"], **params}
            t._db_ready = False
            t0 = time.monotonic()
            with pytest.raises(err):
                fn()
            assert time.monotonic() - t0 < 4


def test_verbindung_wird_wiederverwendet(srv, monkeypatch):
    H, t = srv
    monkeypatch.setattr(H, "protocol_version", "HTTP/1.1")
    ports = []

    def reply(p, b):
        return (204, "") if len(ports) % 2 else (400, {"error": "x", "data": [{"line_number": 1, "error_message": "y"}]})
    H.reply = reply
    do = H.do_POST

    def _do(self):
        ports.append(self.client_address[1])
        do(self)
    monkeypatch.setattr(H, "do_POST", _do)
    for _ in range(4):
        t._send(t._lines([rec({"v": 1})]))
    assert len(ports) == 4 and len(set(ports)) == 1


def test_write_ok_und_aufgeteilt(srv, monkeypatch):
    H, t = srv
    H.reply = lambda p, b: (204, "")
    t.write([rec({"v": 1})])
    path, q, body, head = H.calls[0]
    assert path == "/api/v3/write_lp" and q == {"db": ["dc"], "precision": ["millisecond"], "accept_partial": ["true"]}
    assert body == b"m,connection=A v=1.0 1000" and head["Authorization"] == "Bearer t"
    monkeypatch.setattr(influx3, "BODY_MAX", 60)
    H.calls.clear()
    t.write([rec({"v": i}, ts=i) for i in range(5)])
    assert len(H.calls) == 3 and sum(len(c[2].splitlines()) for c in H.calls) == 5


def reject_field(name):
    """Server, der jede Zeile mit diesem Feld ablehnt."""
    def reply(p, body):
        bad = [{"line_number": i + 1, "error_message": f"invalid column type for column '{name}'", "original_line": ""}
               for i, ln in enumerate(body.decode().split("\n")) if f"{name}=" in ln]
        return (400, {"error": "partial write of line protocol occurred", "data": bad}) if bad else (204, "")
    return reply


def test_abgelehntes_feld_reisst_andere_nicht_mit(srv):
    H, t = srv
    H.reply = reject_field("X")
    t.write([rec({"a": 1}), rec({"X": 1}), rec({"b": 1}), rec({"a": 2}, ts=2000)])
    n, why = t.take_rejected()
    assert n == 1 and "column 'X'" in why
    assert {ln.split(" ")[1] for ln in H.calls[1][2].decode().split("\n")} == {"a=1.0", "X=1.0", "b=1.0"}
    with pytest.raises(DataRejected):
        t.write([rec({"X": 1}), rec({"X": 2}, ts=2000)])


@pytest.mark.parametrize("code,out", [(401, {"error": "the request was not authenticated"}), (429, "voll"), (503, ""),
                                      (302, ""), (422, {"error": "Adding a new database would exceed limit of 5 databases"})])
def test_fehler_behalten_daten(srv, code, out):
    H, t = srv
    H.reply = lambda p, b: (code, out)
    with pytest.raises(RuntimeError) as e:
        t.write([rec({"v": 1})])
    assert not isinstance(e.value, DataRejected) and str(code) in str(e.value)


def test_datenbank_mit_aufbewahrung_nur_einmal_anlegen(srv):
    H, t = srv
    t.params["keep_days"] = 30
    H.reply = lambda p, b: (409, "gibt es") if "configure" in p else (204, "")
    t.write([rec({"v": 1})])
    t.write([rec({"v": 1})])
    assert [c[0] for c in H.calls] == ["/api/v3/configure/database", "/api/v3/write_lp", "/api/v3/write_lp"]
    assert json.loads(H.calls[0][2]) == {"db": "dc", "retention_period": "30d"}


# ------------------------------------------------------------------ Lesen
def test_dateigrenze_teilt_zeitraum(srv):
    """Core lehnt lange Zeiträume ab: Abschnitte lückenlos, ohne Überlappung, und exakt zusammengerechnet."""
    H, t = srv
    seen = []
    H3 = 3600_000

    def reply(p, body):
        b = json.loads(body)
        if "information_schema" in b["q"]:
            return 200, '{"column_name":"connection","data_type":"Dictionary(Int32, Utf8)"}\n{"column_name":"v","data_type":"Float64"}\n'
        import re
        a, e = map(int, re.findall(r"to_timestamp_millis\((\d+)\)", b["q"]))
        if e - a > 72 * H3:
            return 500, "External error: Query would scan 432 Parquet files, exceeding the file limit. InfluxDB"
        seen.append((a, e))
        return 200, json.dumps({"t": 0, "s0": 10.0, "n0": 2, "a0": float(len(seen)), "b0": 5.0 + len(seen)}) + "\n"
    H.reply = reply
    end = 10 * 86400
    r = t.history("m", "A", ["v"], 0, end, 86400 * 30, "stats")["v"]
    assert seen[0][0] == 0 and seen[-1][1] == end * 1000 + 1
    assert all(x[1] == y[0] for x, y in zip(seen, seen[1:]))
    k = len(seen)
    assert k == 4 and r == [[0, 5.0, 1.0, 5.0 + k, 2 * k]]
    n = len(H.calls)
    t.history("m", "A", ["v"], 0, end, 60)          # gemerkt: kein weiterer Fehlversuch
    assert len(H.calls) - n == 1 + k


def test_gesamtfrist(srv):
    H, t = srv
    H.reply = lambda p, b: (200, "")
    t.deadline = time.monotonic() - 1
    with pytest.raises(TimeoutError):
        t.history("m", "A", ["v"], 0, 10, 60)


def test_verbindungstest_meldungen(srv):
    H, t = srv
    H.reply = lambda p, b: (401, {"error": "x"})
    with pytest.raises(RuntimeError, match="Token wird abgelehnt"):
        t.test()
    H.reply = lambda p, b: (200, "<html>")
    with pytest.raises(RuntimeError, match="keine InfluxDB 3"):
        t.test()
    H.extra = {"X-Influxdb-Version": "v2.7.11"}
    H.reply = lambda p, b: (204, "")
    with pytest.raises(RuntimeError, match="InfluxDB 2.7.11"):
        t.test()


# ------------------------------------------------------------------ echte InfluxDB 3
@pytest.fixture
def real():
    raw = os.environ.get("DC_TEST_INFLUX3")
    if not raw:
        pytest.skip("DC_TEST_INFLUX3 nicht gesetzt")
    t = TARGET_TYPES["influxdb3"](json.loads(raw))
    meas = f"i3_{time.time_ns()}"                    # gelöschte Tabellennamen sperrt der Server eine Weile
    yield t, meas
    for m in (meas, "_" + meas):
        t._request("DELETE", "/api/v3/configure/table", params={"db": t._db, "table": m})
    t.close()


def test_echt_schreiben_und_lesen(real):
    t, meas = real
    assert "InfluxDB 3" in t.test()["info"]
    t0 = (int(time.time()) // 3600 - 5) * 3600
    recs = []
    for i in range(0, 7200, 10):                     # 2 h alle 10 s, Spitzen je Stunde
        v = 30.0 + (25.0 if i % 3600 == 600 else 0.0) - (10.0 if i % 3600 == 1200 else 0.0)
        recs.append(rec({"Vorlauf": v}, (t0 + i) * 1000, meas, "WP"))
        recs.append(rec({"An": i % 20 == 0}, (t0 + i) * 1000, meas, "WP"))
    recs.append(rec({"Status": 'Hei"z\\en\nü'}, t0 * 1000, meas, "WP"))
    recs.append(rec({"Fremd": 5.0}, t0 * 1000, meas, "Andere"))
    t.write(recs)
    t.write(recs[:50])                               # Wiederholung aus dem Puffer verdoppelt nichts
    h = t.history(meas, "WP", ["Vorlauf", "An", "Status", "Nix"], t0, t0 + 7199, 3600, "stats")
    assert [(r[0] // 1000, r[2], r[3], r[4]) for r in h["Vorlauf"]] == [(t0, 20.0, 55.0, 360), (t0 + 3600, 20.0, 55.0, 360)]
    assert abs(h["Vorlauf"][0][1] - (30 + 15 / 360)) < 1e-9
    assert h["An"][0][1:] == [0.5, 0.0, 1.0, 360] and h["Status"] == [] and h["Nix"] == []
    assert t.history(meas, "WP", ["Vorlauf"], t0, t0 + 7199, 3600, "max")["Vorlauf"][0][1] == 55.0
    ex = t.extremes(meas, "WP", ["Vorlauf", "Status", "An"], t0, t0 + 7199)
    vl = ex["Vorlauf"]
    assert (vl["n"], vl["min"], vl["max"], vl["min_ms"], vl["max_ms"]) == (720, 20.0, 55.0, (t0 + 1200) * 1000, (t0 + 600) * 1000)
    assert "Status" not in ex and ex["An"]["mean"] == 0.5
    st = {s["field"]: s for s in t.stored_fields([meas, "i3_gibtsnicht"], "WP", t0 - 60, t0 + 7200)}
    assert set(st) == {"Vorlauf", "An", "Status"} and st["Vorlauf"]["count"] == 720
    assert st["Vorlauf"]["last_ms"] == (t0 + 7190) * 1000 and st["Status"]["text"]
    assert t.stored_fields([meas], "W'P\" or 1=1 --", t0, t0 + 7200) == []
    assert t.size()["used"] >= 0


def test_echt_typwechsel_und_sondernamen(real):
    t, meas = real
    now = int(time.time()) * 1000
    t.write([rec({"X": 1.0}, now, meas)])
    t.write([rec({"X": "Text"}, now + 1000, meas), rec({"Gut": 2.0}, now + 1000, meas), rec({"time": 1.0}, now + 1000, meas)])
    assert t.take_rejected()[0] == 2
    names = ["a b", "a,b", "a=b", 'a"b', "a\\b", "a\\", "Wärme[0].x", "a\\,b", "A", "a", "a'b", "#x"]
    odd = "#" + meas
    t.write([rec({n: float(i)}, now, odd, "C:\\ x,y=z\\") for i, n in enumerate(names)])
    assert t.take_rejected()[0] == 0
    h = t.history(odd, "C:\\ x,y=z\\", names, now / 1000 - 5, now / 1000 + 5, 60)
    assert [[p[1] for p in h[n]] for n in names] == [[float(i)] for i in range(len(names))]
    g = t.history(meas, "A", ["Gut", "X"], now / 1000 - 5, now / 1000 + 5, 60)
    assert g["Gut"][0][1] == 2.0 and len(g["X"]) == 1


def test_echt_spaltengrenze(real):
    """Core: höchstens 500 Spalten je Tabelle. Was passt, wird geschrieben, der Rest als abgelehnt gezählt."""
    t, meas = real
    now = int(time.time()) * 1000
    t.write([rec({f"v{i}": 1.0}, now, meas) for i in range(600)])
    n, why = t.take_rejected()
    if n:
        assert n == 101 and "column limit" in why    # connection zählt mit
