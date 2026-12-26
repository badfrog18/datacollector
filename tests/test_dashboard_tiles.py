"""Neue Dashboard-Kacheln: Prüfung, Balken/Heatmap/Zeitleiste, Alarme, Anlagenbild (app/dashboard.py, dash_data.py, dash_images.py).

Die HTTP-Tests lesen aus der internen Datenbank (SQLite), laufen also ohne Datenbankserver.
"""
import base64
import io
import os
import sys
import time
from datetime import datetime

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.web import dashboards, dbquery, watch  # noqa: E402
from app import apitokens, auth, dash_data, dash_images, dashboard, store  # noqa: E402

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><rect width="9" height="9" style="fill:url(\'#g\')"/></svg>'


def one(tile, known=None):
    return dashboard.clean({"name": "x", "tiles": [tile]}, set(), known)["tiles"][0]


# ---------- Prüfen/Normieren ----------
def test_old_tiles_unchanged():
    """Bestehende Kacheln bekommen keine neuen Felder (Export, MCP, ältere Versionen)."""
    for kind in ("value", "gauge", "spark"):
        assert set(one({"kind": kind, "c": "a", "f": "b", "items": [1], "thr": 3})) == {
            "id", "kind", "c", "f", "title", "w", "h", "min", "max", "lo", "hi", "dec", "range_s"}


def test_clean_new_kinds():
    v = {"c": "a", "f": "b"}
    b = one({"kind": "bars", **v, "period": "monat", "compare": True, "min": "0", "max": "500"})
    assert (b["period"], b["count"], b["compare"], b["max"]) == ("monat", 12, True, 500.0)
    assert one({"kind": "bars", **v, "period": "x", "count": 999})["count"] == dashboard.MAX_BARS
    assert one({"kind": "heatmap", **v, "weeks": 3})["weeks"] == 4
    lamp = one({"kind": "lamp", **v, "mode": "fault", "inv": True, "on_lbl": "x" * 99})
    assert lamp["mode"] == "fault" and lamp["inv"] and lamp["thr"] == 0.5 and len(lamp["on_lbl"]) == 30
    assert (one({"kind": "level", **v})["min"], one({"kind": "level", **v})["max"]) == (0.0, 100.0)
    t = one({"kind": "timeline", "items": [v], "range_s": 259200, "thr": "50"})
    assert t["range_s"] == 259200 and t["thr"] == 50.0 and t["c"] == ""
    f = one({"kind": "flow", "items": [{**v, "role": "pv"}, {**v, "role": "grid", "inv": True}]})
    assert f["items"][1] == {**v, "label": "", "role": "grid", "inv": True}
    p = one({"kind": "image", "img": "0" * 16, "items": [{**v, "x": 12.345, "y": 0}]})
    assert (p["items"][0]["x"], p["items"][0]["y"]) == (12.35, 0.0) or p["items"][0]["x"] == 12.34
    assert one({"kind": "alarms"})["scope"] == "dash"
    assert dashboard.tile_vars(f) == [("a", "b"), ("a", "b")]


@pytest.mark.parametrize("tile,msg", [
    ({"kind": "multi"}, "Mindestens"),
    ({"kind": "multi", "items": [{"c": "a", "f": "b"}] * 7}, "Höchstens 6"),
    ({"kind": "multi", "items": "x"}, "Variablenliste"),
    ({"kind": "timeline", "items": [{"c": "a", "f": "zz"}]}, "nicht gefunden"),
    ({"kind": "timeline", "items": [{"c": "a", "f": "b"}], "thr": "x"}, "Schaltschwelle"),
    ({"kind": "flow", "items": [{"c": "a", "f": "b", "role": "x"}]}, "Rolle"),
    ({"kind": "flow", "items": [{"c": "a", "f": "b", "role": "pv"}] * 2}, "nur einmal"),
    ({"kind": "image", "img": "../../etc", "items": []}, "hochladen"),
    ({"kind": "image", "img": "0" * 16, "items": [{"c": "a", "f": "b", "x": 101}]}, "Prozent"),
    ({"kind": "bars"}, "Variable wählen"),
])
def test_clean_new_errors(tile, msg):
    with pytest.raises(ValueError, match=msg):
        one(tile, {("a", "b")})


# ---------- Rechnen ----------
def P(ts, mean, lo=None, hi=None):
    return [ts * 1000, mean, mean if lo is None else lo, mean if hi is None else hi, 5]


def test_timeline_runtime_starts():
    pts = [P(0, 0), P(10, 1), P(20, 1), P(30, 0), P(40, 1)]
    r = dash_data.timeline(pts, 0, 50, 10)
    assert [s[:3] for s in r["seg"]] == [[0, 10000, 0], [10000, 30000, 1], [30000, 40000, 0], [40000, 50000, 1]]
    assert (r["on_s"], r["starts"], r["approx"]) == (30, 2, False)
    # Zustand vor dem Zeitraum zählt nicht als Start
    r = dash_data.timeline(pts, 20, 50, 10)
    assert (r["on_s"], r["starts"]) == (20, 1)


def test_timeline_mixed_gap_and_outage():
    r = dash_data.timeline([P(0, 0), P(10, .3, 0, 1), P(20, 0)], 0, 30, 10)
    assert (r["on_s"], r["starts"], r["approx"]) == (3, 1, True)
    r = dash_data.timeline([P(0, 1), P(10, .5, 0, 1), P(20, 0)], 0, 30, 10)
    assert r["starts"] == 0    # nur ausgeschaltet
    # nur bei Änderung: Lücke füllen; länger als max_gap: unbekannt statt „läuft weiter“
    pts = [P(0, 1), P(100, 1)]
    assert dash_data.timeline(pts, 0, 110, 10, max_gap=None)["on_s"] == 110
    r = dash_data.timeline(pts, 0, 500, 10, max_gap=30)
    assert r["on_s"] == 20 and [s[2] for s in r["seg"]] == [1, None, 1]
    assert dash_data.timeline([], 0, 10, 1) == {"seg": [], "on_s": 0, "starts": 0, "approx": False}
    assert dash_data.timeline([P(0, 900)], 0, 10, 10, thr=1000)["on_s"] == 0


def test_bars_and_heatmap():
    now = datetime(2026, 3, 15, 12, 30).timestamp()
    a, b = dash_data.bar_range("monat", 12, True, None, now)
    assert datetime.fromtimestamp(a) == datetime(2024, 4, 1) and datetime.fromtimestamp(b) == datetime(2026, 4, 1)
    s = dash_data.split_bars([[i, i + 1, i, 0, 0] for i in range(4)], 2, True)
    assert s == {"bars": [[2, 3, 2], [3, 4, 3]], "prev": [[0, 1, 0], [1, 2, 1]]}
    assert dash_data.mean_bars([[0, 1.0], [5000, 3.0], [10000, 9.0]], [0, 10, 20, 30]) == [[0, 10, 2.0], [10, 20, 9.0], [20, 30, None]]
    m = dash_data.heatmap([(datetime(2026, 3, 9, 7).timestamp(), 2.0), (datetime(2026, 3, 16, 7).timestamp(), 4.0)])
    assert m[0][7] == 3.0 and m[1][7] is None and len(m) == 7 and len(m[0]) == 24


def test_cache_expires_and_is_bounded():
    dash_data.cache_clear()
    dash_data.cache_put("a", 1, 10, now=100)
    assert dash_data.cache_get("a", 105) == 1 and dash_data.cache_get("a", 111) is None
    for i in range(1000):
        dash_data.cache_put(str(i), i, 1000, now=100)
    assert len(dash_data._CACHE) <= dash_data.MAX_CACHE
    dash_data.cache_clear()


# ---------- Bilder ----------
def test_image_formats():
    from PIL import Image
    for fmt, mime in (("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp"), ("GIF", "image/gif")):
        b = io.BytesIO()
        Image.new("RGB", (40, 20), "red").save(b, fmt)
        assert dash_images.validate(b.getvalue()) == (mime, 40, 20)
    assert dash_images.validate(SVG) == ("image/svg+xml", 200, 100)


@pytest.mark.parametrize("inner", [
    b"<script>alert(1)</script>", b'<rect onload="alert(1)"/>', b"<foreignObject><p/></foreignObject>",
    b'<image href="http://x/y.png"/>', b'<image xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="file:///etc/passwd"/>',
    b'<a href="#x"/>', b'<style>@import "http://x";</style>', b'<rect style="fill:url( \'http://x\')"/>',
    b'<set attributeName="href" to="javascript:alert(1)"/>', b'<image href="data:image/svg+xml;base64,AAAA"/>'])
def test_svg_rejected(inner):
    with pytest.raises(dash_images.ImageError):
        dash_images.validate(SVG.replace(b"</svg>", inner + b"</svg>"))


@pytest.mark.parametrize("data", [
    b"", b"<html><svg></svg></html>", b"\x89PNG\r\n\x1a\nkaputt", b"BM123", b"%PDF-1.4", b"<svg",
    b'<!DOCTYPE svg [<!ENTITY a "b">]>' + SVG, b'<svg xmlns="http://www.w3.org/2000/svg"/>',
    SVG.replace(b"0 0 200 100", b"0 0 90000 10"), b"\xff\xd8\xff" + b"0" * (dash_images.MAX_BYTES + 1)])
def test_image_rejected(data):
    with pytest.raises(dash_images.ImageError):
        dash_images.validate(data)


@pytest.mark.parametrize("inner", [
    '<h:meta xmlns:h="http://www.w3.org/1999/xhtml" http-equiv="refresh" content="0;url=http://x"/>',
    '<h:form xmlns:h="http://www.w3.org/1999/xhtml" action="http://x"/>', '<metadata><h:img xmlns:h="http://www.w3.org/1999/xhtml" src="http://x"/></metadata>',
    '<m:math xmlns:m="http://www.w3.org/1998/Math/MathML"/>', '<x:y xmlns:x="urn:unbekannt"/>', "<iframe/>", "<unbekannt/>",
    '<?xml-stylesheet href="http://x/a.css"?>', "<style><title/>@import 'http://x';</style>",
    r"<style>a{fill:\75rl(http://x)}</style>", r"<style>@\69mport 'http://x';</style>", "<style>a{fill:u/**/rl(http://x)}</style>",
    '<style>a{background:image-set("http://x" 1x)}</style>', '<style>a{background:image("http://x")}</style>',
    '<rect fill="url(http://x#a)"/>', '<rect filter="url(//x/a.svg#f)"/>', '<rect cursor="url(http://x), auto"/>',
    r'<rect fill="\75rl(http://x)"/>', '<rect class="a" data-x="java&#9;script:alert(1)"/>', '<g xml:base="http://x/"><use href="#a"/></g>'])
def test_svg_bypasses_rejected(inner):
    with pytest.raises(dash_images.ImageError):
        dash_images.validate(SVG.replace(b"</svg>", inner.encode() + b"</svg>"))


def test_svg_stylesheet_before_root_rejected():
    with pytest.raises(dash_images.ImageError):
        dash_images.validate(b'<?xml version="1.0"?><?xml-stylesheet type="text/xsl" href="http://x"?>' + SVG)


def test_svg_from_drawing_programs_accepted():
    """Übliche Ausgabe von Inkscape, Illustrator und Visio darf die Erlaubnisliste nicht treffen."""
    svg = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<!-- Created with Inkscape -->
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
 xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd" xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
 xmlns:cc="http://creativecommons.org/ns#" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:x="adobe:ns:meta/"
 xmlns:v="http://schemas.microsoft.com/visio/2003/SVGExtensions/" width="210mm" height="297mm" viewBox="0 0 210 297" xml:space="preserve"
 inkscape:export-filename="C:\\Bilder\\heizung.png" sodipodi:docname="heizung.svg">
<sodipodi:namedview pagecolor="#fff"><inkscape:grid type="xygrid"/></sodipodi:namedview>
<metadata><?xpacket begin="" id="W5M0"?><x:xmpmeta/><?xpacket end="w"?><rdf:RDF><cc:Work rdf:about=""><dc:format>image/svg+xml</dc:format>
<cc:license rdf:resource="http://creativecommons.org/licenses/by/4.0/"/></cc:Work></rdf:RDF></metadata>
<v:documentProperties v:langID="1031"/>
<style type="text/css"><![CDATA[ /* Farben */ .st0{fill:url(#g);stroke:#000;font-family:'Arial'} ]]></style>
<defs><linearGradient id="g" xlink:href="#h"><stop offset="0" stop-color="red"/></linearGradient>
<filter id="f"><feGaussianBlur stdDeviation="2"/><feMerge><feMergeNode in="SourceGraphic"/></feMerge></filter>
<clipPath id="c"><rect width="9" height="9"/></clipPath><marker id="m"><path d="M0 0L9 9"/></marker></defs>
<g inkscape:groupmode="layer" inkscape:label="Kessel \\ 1" clip-path="url(#c)" filter="url('#f')" id="a\\b" class="st0">
<text style="-inkscape-font-specification:'Arial, Normal'"><tspan>Vorlauf °C</tspan></text><use xlink:href="#m"/>
<image xlink:href="data:image/png;base64,AAAA"/></g></svg>"""
    assert dash_images.validate(svg.encode())[0] == "image/svg+xml"


def test_svg_check_stays_fast():
    t0 = time.monotonic()
    for part in ("/*", "url", "url( ", "@"):
        body = "<style>" + part * (1_900_000 // len(part)) + "</style>"
        try:
            dash_images.validate(SVG.replace(b"</svg>", body.encode() + b"</svg>"))
        except dash_images.ImageError:
            pass
    assert time.monotonic() - t0 < 5


def test_images_total_size(client, monkeypatch):
    monkeypatch.setattr(dash_images.save, "__defaults__", ("", None, 3 * len(SVG)))
    svgs = [SVG.replace(b'width="9"', b'width="%d"' % i) for i in range(1, 5)]
    for s in svgs[:3]:
        dash_images.save(s)
    dash_images.save(svgs[0])                         # schon vorhanden: zählt nicht doppelt
    with pytest.raises(dash_images.ImageError, match="zusammen"):
        dash_images.save(svgs[3])
    assert dash_images.import_([{"data": base64.b64encode(svgs[3]).decode()}]) == 1   # alter Export bleibt einspielbar


# ---------- HTTP mit interner Datenbank ----------
@pytest.fixture()
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    from app.internal_db import SqliteTarget
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    store.db()
    dash_data.cache_clear()
    for name, role in (("admin", "admin"), ("bea", "bearbeiter"), ("bet", "betrachter")):
        auth.create_user({"username": name, "display": name, "pw_hash": auth.hash_pw("geheim123"), "role": role})
    cid = store.create_connection({"name": "WP", "type": "simulator", "enabled": False, "interval_s": 60, "params": {}})
    store.create_variable(cid, {"name": "Verdichter", "params": {}})
    store.create_variable(cid, {"name": "Vorlauf", "params": {}, "unit": "°C"})
    store.create_variable(cid, {"name": "Strom", "params": {}, "unit": "kWh", "meter": {"kind": "strom_bezug", "unit": "kWh"}})
    ids = {v["name"]: str(v["id"]) for v in store.list_variables(cid)}
    tid = store.create_target({"name": "Intern", "type": "sqlite", "enabled": True, "params": {}})
    now = time.time()
    t = SqliteTarget({})
    recs = []
    for i in range(0, 86 * 24):       # 86 Tage stündlich, je Stunde 1 kWh
        recs.append((now - i * 3600, {"Strom": float(10000 - i), "Vorlauf": 35.0}))
    for i in range(0, 240):           # 4 h je Minute: 30 min an, 30 min aus
        recs.append((now - i * 60, {"Verdichter": (i // 30) % 2 == 0}))
    t.write([{"measurement": "WP", "tags": {"connection": "WP"}, "fields": f, "ts_ms": int(ts * 1000)} for ts, f in recs])
    t.close()
    monkeypatch.setattr(main.manager, "status", lambda: {cid: {"running": True, "values": {
        ids["Vorlauf"]: {"value": 35.5, "ts": time.time()}, ids["Verdichter"]: {"value": True, "ts": time.time()}}}})
    c = TestClient(main.app)
    c.tid, c.main, c.cid = tid, main, cid
    yield c
    dash_data.cache_clear()
    if store._db is not None:
        store._db.close()
    store._db = None


def H(user):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:geheim123".encode()).decode()}


def W(f, **k):
    return {"c": "WP", "f": f, **k}


def test_http_tiles_from_internal_db(client, monkeypatch):
    c = client
    r = c.post("/api/dashboards", headers=H("bea"), json={"name": "Alles", "target": c.tid, "tiles": [
        {"kind": "bars", **W("Strom"), "period": "tag", "count": 5, "compare": True},
        {"kind": "bars", **W("Vorlauf"), "period": "woche", "count": 3},
        {"kind": "heatmap", **W("Strom"), "weeks": 12},
        {"kind": "timeline", "range_s": 21600, "items": [W("Verdichter")]},
        {"kind": "multi", "range_s": 86400, "items": [W("Vorlauf"), W("Strom")]},
        {"kind": "flow", "items": [W("Vorlauf", role="pv")]}]})
    assert r.status_code == 200, r.text
    d = r.json()
    bars, mean, heat, tl, mul, fl = [t["id"] for t in d["tiles"]]
    calls = []
    orig = dbquery.run

    async def run(*a):
        calls.append(dbquery._db_busy["_total"])
        return await orig(*a)
    monkeypatch.setattr(dbquery, "run", run)
    x = c.post(f"/api/dashboards/{d['id']}/spark", json={}, headers=H("bet")).json()
    assert "error" not in x, x
    e = x["extra"]
    assert len(e[bars]["bars"]) == len(e[bars]["prev"]) == 5 and e[bars]["mode"] == "meter" and e[bars]["unit"] == "kWh"
    assert 23 <= e[bars]["bars"][-2][2] <= 25
    assert e[mean]["mode"] == "mean" and [b[2] for b in e[mean]["bars"]] == [35.0] * 3 and e[mean]["prev"] is None
    cells = [v for row in e[heat]["m"] for v in row]
    assert None not in cells and 0.9 < sum(cells) / 168 < 1.1    # 12 Wochen, trotz höchstens 2000 Balken je Abfrage
    row = e[tl]["rows"][0]
    assert 6600 <= row["on_s"] <= 7800 and 3 <= row["starts"] <= 5
    assert row["seg"][0][2] == 1 or row["seg"][0][2] == 0
    assert x["series"][f"{mul}:0"] and x["series"][f"{mul}:1"]
    assert set(calls) == {0}, "Abfragen müssen nacheinander laufen"
    n = len(calls)
    assert c.post(f"/api/dashboards/{d['id']}/spark", json={}, headers=H("admin")).json() == x
    assert len(calls) == n, "zweiter Betrachter bekommt die gemeinsame Antwort"
    from app.web import dashboards
    dashboards._spark_cache.clear()
    c.post(f"/api/dashboards/{d['id']}/spark", json={}, headers=H("admin"))
    assert len(calls) - n == 1, "Balken, Heatmap, Zeitleiste aus dem Zwischenspeicher"
    live = c.get(f"/api/dashboards/{d['id']}/live", headers=H("bet")).json()["tiles"]
    assert live[fl]["items"][0]["value"] == 35.5 and live[tl]["items"][0]["value"] is True


def test_http_alarm_tile_scope_and_viewer(client, monkeypatch):
    c = client
    feed = [{"key": "limit:1", "kind": "limit", "name": "heiß", "connection": "WP", "variable": "Vorlauf", "since": 2},
            {"key": "limit:2", "kind": "limit", "name": "fremd", "connection": "X", "variable": "y", "since": 3},
            {"key": f"fault:c{c.cid}", "kind": "fault", "name": "Verbindung", "connection": None, "variable": None, "since": 1,
             "detail": "timeout 10.0.0.5"}]
    monkeypatch.setattr(watch, "alarm_feed", lambda: feed)
    d = c.post("/api/dashboards", headers=H("admin"), json={"name": "A", "tiles": [
        {"kind": "value", **W("Vorlauf")}, {"kind": "alarms"}, {"kind": "alarms", "scope": "all"}]}).json()
    _, dash, alle = [t["id"] for t in d["tiles"]]
    a = c.get(f"/api/dashboards/{d['id']}/live", headers=H("admin")).json()["tiles"]
    assert [x["name"] for x in a[dash]["alarms"]] == ["heiß", "Verbindung"] and len(a[alle]["alarms"]) == 3
    assert "10.0.0.5" in str(a)
    assert "10.0.0.5" not in c.get(f"/api/dashboards/{d['id']}/live", headers=H("bet")).text


def test_http_image_rights_headers_export_gc(client):
    c = client
    up = "/api/dashboards/images"
    assert c.post(up, content=SVG, headers=H("bet")).status_code == 403
    assert c.post(up, content=b"<svg><script/></svg>", headers=H("bea")).status_code == 400
    assert c.post(up, content=b"x" * (dash_images.MAX_BYTES + 1), headers=H("bea")).status_code == 413
    uid = auth.get_user(username="bea")["id"]
    rd, wr = ({"Authorization": "Bearer " + apitokens.create(uid, n, n, 30)[0]} for n in ("read", "write"))
    assert c.post(up, content=SVG, headers=rd).status_code == 403
    assert c.post(up, content=SVG, headers=wr).status_code == 200
    m = c.post(up + "?filename=s.svg", content=SVG, headers=H("bea")).json()
    assert (m["w"], m["h"]) == (200, 100)
    url = f"{up}/{m['id']}"
    assert c.get(url).status_code == 401 and c.get(url, headers=H("bet")).status_code == 404   # noch nirgends freigegeben
    tile = {"kind": "image", "img": m["id"], "items": [W("Vorlauf", x=10, y=20)]}
    assert c.post("/api/dashboards", headers=H("bea"), json={"name": "B", "tiles": [{**tile, "img": "f" * 16}]}).status_code == 400
    d = c.post("/api/dashboards", headers=H("bea"), json={"name": "B", "shared": False, "tiles": [tile]}).json()
    assert c.get(url, headers=H("bet")).status_code == 404
    c.post("/api/dashboards", headers=H("bea"), json={**d, "shared": True})
    r = c.get(url, headers=H("bet"))
    assert r.status_code == 200 and r.content == SVG and r.headers["content-type"] == "image/svg+xml"
    assert "sandbox" in r.headers["content-security-policy"] and "script-src 'self'" not in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-disposition"] == "attachment"
    assert c.get("/api/dashboards", headers=H("bet")).json()["images"][m["id"]]["w"] == 200
    # Export/Import nimmt das Bild mit
    data = store.export_all()
    assert data["dashboard_images"][0]["id"] == m["id"]
    assert c.delete(f"/api/dashboards/{d['id']}", headers=H("bea")).status_code == 200
    assert dash_images.get(m["id"]) is not None          # frisch hochgeladen: bleibt einen Tag
    dash_images.gc(set(), now=time.time() + 2 * 86400)
    assert dash_images.get(m["id"]) is None
    store.import_all(data, replace=True)
    assert dash_images.get(m["id"]) and dashboard.load()[0]["tiles"][0]["img"] == m["id"]


def test_timeline_long_range_counts_each_mixed_bucket_and_thins():
    # drei gemischte Raster hintereinander, davor aus, danach ein: mindestens 3 Wechsel = 2 Starts
    pts = [P(0, 0)] + [P(i * 10, .5, 0, 1) for i in (1, 2, 3)] + [P(40, 1)]
    r = dash_data.timeline(pts, 0, 50, 10)
    assert r["starts"] == 2 and r["approx"]
    pts = [P(i * 300, i % 2) for i in range(8640)]      # 30 Tage, alle 5 min umgeschaltet
    r = dash_data.timeline(pts, 0, 8640 * 300, 300)
    assert r["starts"] == 4320 and r["on_s"] == 4320 * 300 and len(r["seg"]) <= 480


def test_parallel_requests_compute_once(client, monkeypatch):
    import asyncio
    m, n = dashboards, []

    async def slow(*a):
        n.append(1)
        await asyncio.sleep(0.05)
        return {"rows": []}
    monkeypatch.setattr(m, "_dash_timeline", slow)
    t = one({"kind": "timeline", "items": [W("Verdichter")]})

    async def go():
        return await asyncio.gather(*[m._dash_extra(client.tid, t, dashboard.var_index(), time.time()) for _ in range(10)])
    assert asyncio.run(go()) == [{"rows": []}] * 10 and len(n) == 1 and not m._dash_locks


def test_failing_tile_is_not_retried_every_poll(client, monkeypatch):
    m, n = dashboards, []

    async def bad(*a):
        n.append(1)
        raise m.HTTPException(400, "kaputt")
    monkeypatch.setattr(m, "_dash_timeline", bad)
    d = client.post("/api/dashboards", headers=H("bea"), json={"name": "F", "target": client.tid, "tiles": [
        {"kind": "timeline", "items": [W("Verdichter")]}, {"kind": "bars", **W("Strom"), "count": 3}]}).json()
    for _ in range(2):
        e = client.post(f"/api/dashboards/{d['id']}/spark", json={}, headers=H("bea")).json()["extra"]
        assert e[d["tiles"][0]["id"]] == {"error": "kaputt"} and len(e[d["tiles"][1]["id"]]["bars"]) == 3
    assert len(n) == 1
