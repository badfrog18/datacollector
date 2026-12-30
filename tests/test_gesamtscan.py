"""Mittlere Befunde aus dem Gesamtscan vom 30.12.2026 (M1–M10)."""
import http.server
import re
import threading
import time
import types

import pytest

from app import alarms, auth, collector, dash_images, diag, i18n, meter, store
from app.plugins import _http, _sml, bacnet, base, http_sources, load_plugins, sml_d0
from app.web import common, guard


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


@pytest.fixture()
def web():
    """Kleiner HTTP-Server; web.reply(handler) bestimmt die Antwort."""
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            srv.seen.append(dict(self.headers))
            srv.reply(self)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.seen, srv.daemon_threads = [], True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


# ---------------------------------------------------------------- M1
@pytest.mark.parametrize("url,ok", [
    ("http://basis/x", True), ("http://basis/a b", True), ("http://basis:80/x", True), ("https://basis/x", True),
    ("http://BASIS/x", True), ("http://fremd\\@basis/x", False), ("http://basis\\@fremd/x", False),
    ("http://basis@fremd/x", False), ("http://fremd/basis", False), ("http://basis.fremd/", False), ("http://", False),
    ("http://basis:81/x", False), ("http://fremd\t@basis/x", False)])
def test_m1_gleicher_server(url, ok):
    assert _http.same_origin("http://basis/api", url) is ok


def test_m1_keine_zugangsdaten_an_fremden(web):
    def reply(h):
        h.send_response(200)
        h.send_header("Content-Length", "2")
        h.end_headers()
        h.wfile.write(b"{}")
    web.reply = reply
    p = http_sources.HttpJsonPlugin({"base_url": "http://basis.example/", "auth": "Basic", "username": "u", "password": "p"})
    p.s = _http.session(p.params)
    p._request(f"http://127.0.0.1:{web.server_port}\\@basis.example/x")
    assert web.seen and "Authorization" not in web.seen[0]


# ---------------------------------------------------------------- M2
@pytest.mark.parametrize("role,path,limit", [
    ("betrachter", "/api/views/1/history", guard.MAX_VIEWER_BODY), ("bearbeiter", "/api/history", guard.MAX_JSON_BODY),
    (None, "/api/login", guard.MAX_PUBLIC_BODY)])
def test_m2_anfrage_in_stuecken(db, role, path, limit):
    auth.create_user({"username": "a", "pw_hash": "", "role": "admin"})
    c = _client(role or "bearbeiter")
    sent = [0]

    def body():
        for _ in range(200):
            sent[0] += 1 << 20
            yield b" " * (1 << 20)
    r = c.post(path, content=body(), headers={"Content-Type": "application/json", **({"Content-Length": "10"} if role is None else {})})
    assert r.status_code == 413 and r.json() == {"detail": "Anfrage zu groß"}
    assert r.headers["x-frame-options"] == "DENY"


def test_m2_grenzen_je_pfad():
    assert guard._body_limit("/api/backups/upload") == guard.MAX_BODY
    assert guard._body_limit("/api/connections/3/ets-import") == guard.MAX_BODY
    assert guard._body_limit("/api/dashboards") == guard.MAX_JSON_BODY


def test_422_ohne_grosse_eingabe(db):
    c = _client("bearbeiter")
    r = c.post("/api/dashboards", json={"name": 5, "tiles": "x" * 100_000})
    assert r.status_code == 422 and len(r.content) < 2000
    assert {tuple(e["loc"]) for e in r.json()["detail"]} == {("body", "name"), ("body", "tiles")}


# ---------------------------------------------------------------- M3
def test_m3_passwort_nicht_im_fehlertext(db):
    c = _client("bearbeiter")
    cid = store.create_connection({"name": "t", "type": "tasmota", "enabled": False, "interval_s": 5,
                                   "params": {"host": "127.0.0.1:1", "password": "GEHEIM", "timeout": 1}})
    r = c.post(f"/api/connections/{cid}/test").json()
    assert r["ok"] is False and "GEHEIM" not in str(r) and "password=***" in r["error"]


@pytest.mark.parametrize("text,weg", [("Authorization: Bearer abcDEF123456789", "abcDEF123456789"),
                                      ("Basic dXNlcjpwYXNzd29ydA==", "dXNlcjpwYXNzd29ydA=="),
                                      ("Token dct_abcdefghijklmnop ungültig", "abcdefghijklmnop")])
def test_redact_anmeldekoepfe(text, weg):
    assert weg not in diag.redact(text)


def test_redact_laesst_normalen_text():
    for s in ("basic authentication failed", "Digest Anmeldung abgelehnt", "bearer missing"):
        assert diag.redact(s) == s


# ---------------------------------------------------------------- M5
def test_m5_muster_schnell():
    t0 = time.monotonic()
    with pytest.raises(dash_images.ImageError):
        dash_images.validate(b'<svg xmlns="http://www.w3.org/2000/svg" width="' + b"1" * 500_000 + b'x" height="1"/>')
    with pytest.raises(ValueError):
        bacnet.parse_object("a" + " " * 500_000)
    i18n.tr("x: " * 20_000, "en")
    i18n.tr("Port " * 20_000 + "\n", "en")
    assert time.monotonic() - t0 < 5


def _svg(inner, attrs='viewBox="0 0 10 10"'):
    return f'<svg xmlns="http://www.w3.org/2000/svg" {attrs}>{inner}</svg>'.encode()


def test_svg_aufwand_begrenzt():
    t0 = time.monotonic()
    ok = _svg('<defs><pattern id="p"><rect/></pattern></defs><style>.a{fill:red}</style>' + '<path fill="url(#p)"/>' * 5000)
    assert dash_images.validate(ok) == ("image/svg+xml", 10, 10)
    assert dash_images.validate(_svg('<g id="a"><use href="#a"/></g>'))   # Kreis
    bombe = '<g id="g0"><rect/></g>' + "".join(f'<g id="g{i}">' + f'<use href="#g{i - 1}"/>' * 10 + "</g>" for i in range(1, 11))
    tief = "<style>" * 100_000 + "</style>" * 100_000
    for bad in (_svg(bombe), _svg(tief), _svg("", 'viewBox="0 0 1e999 1"'), _svg("<g/>" * 200_000)):
        with pytest.raises(dash_images.ImageError):
            dash_images.validate(bad)
    assert time.monotonic() - t0 < 10


def test_gif_groesse_vor_dem_oeffnen():
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("P", (20, 10)).save(buf, "GIF")
    good = buf.getvalue()
    assert dash_images.validate(good) == ("image/gif", 20, 10)
    i = good.index(b"\x2c\x00\x00\x00\x00")
    for pos in (6, i + 5):
        bad = bytearray(good)
        bad[pos:pos + 4] = b"\xff\x2f\xff\x2f"
        with pytest.raises(dash_images.ImageError, match="Pixel"):
            dash_images.validate(bytes(bad))
    with pytest.raises(dash_images.ImageError):
        dash_images.validate(good[:12])


def test_m5_uebersetzung_wie_bisher():
    """Das lineare Suchen findet dieselben Einsetzungen wie vorher der reguläre Ausdruck."""
    n = 0
    for k in i18n._load("en"):
        if "{0}" not in k:
            continue
        nums = re.findall(r"\{(\d+)\}", k)
        if len(set(nums)) != len(nums):
            continue
        lits = re.split(r"\{\d+\}", k)
        rx = re.compile("^" + re.sub(r"\\\{(\d+)\\\}", r"(?P<p\1>.+?)", re.escape(k)) + "$", re.S)
        for fill in ("7", "a: b", "Ä (x), y", ""):
            s = re.sub(r"\{(\d+)\}", lambda m: fill and fill + m.group(1), k)
            m = rx.match(s)
            assert i18n._fit(lits, nums, s) == ({x: m.group("p" + x) for x in nums} if m else None), (k, s)
            n += 1
    assert n > 500


# ---------------------------------------------------------------- M6
def test_m6_timeout_begrenzt():
    assert base.timeout_s({"timeout": 1e9}, 5) == 60 and base.timeout_s({"timeout": "nan"}, 5) == 5
    assert base.timeout_s({}, 5) == 5 and base.timeout_s({"timeout": "x"}, 5) == 5 and base.timeout_s({"timeout": -3}, 5) == 0.1
    assert http_sources.EvccPlugin({"timeout": "99999"}).timeout == 60


def test_m6_hoechstzahl_gleichzeitiger_tests():
    import asyncio
    from fastapi import HTTPException
    go = threading.Event()
    busy, peak = [0], [0]

    def slow():
        busy[0] += 1
        peak[0] = max(peak[0], busy[0])
        go.wait(10)
        busy[0] -= 1
        return 1

    async def main():
        ts = [asyncio.create_task(common.run_probe(slow)) for _ in range(common.PROBE_MAX + common.PROBE_QUEUE + 5)]
        await asyncio.sleep(0.5)
        go.set()
        return await asyncio.gather(*ts, return_exceptions=True)
    res = asyncio.run(main())
    assert peak[0] <= common.PROBE_MAX
    assert sum(isinstance(r, HTTPException) and r.status_code == 429 for r in res) == 5
    assert res.count(1) == common.PROBE_MAX + common.PROBE_QUEUE


# ---------------------------------------------------------------- M7, M9: Lesezyklus
def _worker(monkeypatch, value, variables=None):
    vs = variables or [{"id": 1, "name": "a", "params": {}, "enabled": 1}, {"id": 2, "name": "b", "params": {}, "enabled": 1}]
    monkeypatch.setattr(store, "list_variables", lambda *a, **k: vs)
    sent = []
    monkeypatch.setattr(collector.targets, "dispatch", lambda t, recs: sent.extend(recs))
    w = collector.Worker({"id": 1, "name": "c", "type": "x", "params": {}, "interval_s": 1})
    w.plugin = types.SimpleNamespace(read=lambda v: value() if callable(value) else value)
    return w, sent


def test_m7_riesige_zahl_stoppt_nichts(monkeypatch):
    w, sent = _worker(monkeypatch, {1: 10 ** 400, 2: 5})
    w._cycle()
    assert [r["fields"] for r in sent] == [{"b": 5.0}]
    assert w.values[1]["error"] == "Zahl zu groß"
    w, sent = _worker(monkeypatch, {1: {"x": 10 ** 400, "y": 1}, 2: 5})
    w._cycle()
    assert sent[0]["fields"] == {"a.y": 1.0}
    assert alarms._value({"value": 10 ** 400}) is None and not alarms._is_num(10 ** 400)


def test_m7_faktor_mit_ueberlauf():
    assert collector._apply_scale(2 ** 1023, {"scale": 4, "offset": 0.5}) == float("inf")


def test_unendlich_haelt_zaehler_nicht_an(db):
    cfg = {"kind": "strom_bezug"}
    assert meter.process(1, cfg, 100.0)[0] == 100.0
    for bad in (float("inf"), float("-inf"), float("nan"), 10 ** 400):
        assert meter.process(1, cfg, bad)[0] is None
    assert meter.process(1, cfg, 101.0)[0] == 101.0


def test_m9_felder_begrenzt(monkeypatch):
    monkeypatch.setattr(collector, "MAX_FIELDS", 10)
    n = [0]

    def value():
        n[0] += 1
        return {1: {f"k{n[0]}_{i}": i for i in range(6)}, 2: 1}
    w, sent = _worker(monkeypatch, value)
    for _ in range(3):
        w.due.clear()
        w._cycle()
    names = {f for r in sent for f in r["fields"] if f.startswith("a.")}
    assert len(names) == 10
    assert "Feldnamen" in w.values[1]["event"]


def test_m9_antwortgroesse_und_dauer(web, monkeypatch):
    monkeypatch.setattr(_http, "MAX_RESPONSE", 1 << 20)

    def endless(h):
        h.send_response(200)
        h.end_headers()
        try:
            while True:
                h.wfile.write(b"x" * 65536)
        except OSError:
            pass
    web.reply = endless
    with pytest.raises(ConnectionError, match="zu groß"):
        _http.get_json(_http.anon_session({}), f"http://127.0.0.1:{web.server_port}/", 5)


# ---------------------------------------------------------------- M8
def _tele(scaler: bytes, value: bytes = b"\x62\x07"):
    entry = b"\x77\x07\x01\x00\x01\x08\x00\xff\x01\x01\x62\x1e" + scaler + value + b"\x01"
    body = entry + b"\x00" * (-len(entry) % 4)
    fr = _sml.START + body + b"\x1b\x1b\x1b\x1b\x1a\x00"
    return fr + _crc(fr)


def _crc(b):
    return _sml.crc16_x25(b).to_bytes(2, "big")


def test_m8_sml_scaler():
    assert _sml.obis_values(_tele(b"\x52\xff")) == {"1-0:1.8.0": (0.7, "Wh")}
    assert _sml.obis_values(_tele(b"\x52\x02")) == {"1-0:1.8.0": (700, "Wh")}
    t0 = time.monotonic()
    assert _sml.obis_values(_tele(b"\x55\x7f\xff\xff\xff")) == {}          # 10 ** 2147483647
    with pytest.raises(ValueError):
        _sml.obis_values(_tele(b"\x5b" + b"\x7f" * 10))
    assert time.monotonic() - t0 < 1


def test_d0_puffer_begrenzt():
    p = sml_d0.SmlD0Plugin({"protocol": sml_d0.D0, "d0_request": "nein", "timeout": 1})
    p.ser = types.SimpleNamespace(reset_input_buffer=lambda: None, read=lambda n: b"/" * 65536)
    with pytest.raises(TimeoutError):
        p._telegram()


# ---------------------------------------------------------------- M10
def test_m10_bericht_und_vorschau_begrenzt(db, monkeypatch):
    from app import report, retention
    from app.web import dbquery
    seen = {}

    def build(rep, a, b, deadline=None):
        seen["bericht"] = (deadline, dbquery._db_busy["_total"])
        raise report.ReportError("x")

    def preview(t, deadline=None):
        seen["vorschau"] = (deadline, dbquery._db_busy["_total"])
        return {}
    monkeypatch.setattr(report, "build", build)
    monkeypatch.setattr(report, "get_report", lambda i: {"id": "a", "kind": "tag", "name": "n"})
    monkeypatch.setattr(retention, "preview", preview)
    c = _client("admin")
    tid = store.create_target({"name": "t", "type": "influxdb", "enabled": False, "params": {}})
    assert c.post("/api/reports/render", json={"id": "a"}).status_code == 400
    assert c.post(f"/api/targets/{tid}/retention/preview").status_code == 200
    for d, busy in seen.values():
        assert 0 < d - time.monotonic() <= 60 and busy == 1
