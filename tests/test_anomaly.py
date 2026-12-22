"""Tests für die Anomalie-Erkennung (app/anomaly.py).

Ausführen:  python -m pytest tests
"""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.web import watch  # noqa: E402
from app import anomaly  # noqa: E402
from app.anomaly import Engine, clean_rule, message, robust  # noqa: E402

DAY = 86400
T0 = 1_767_225_600   # 2026-01-01 00:00 UTC, Donnerstag


@pytest.fixture(autouse=True)
def utc():
    old = os.environ.get("TZ")
    os.environ["TZ"] = "UTC"
    time.tzset()
    yield
    if old is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = old
    time.tzset()


def mk_engine():
    saved = {}
    return Engine(load=lambda rid: saved.get(rid), save=lambda rid, st: saved.__setitem__(rid, st)), saved


def rule(**kw):
    base = {"id": "a1", "name": "Nachtverbrauch", "vid": 7, "mode": "level", "slot_min": 60, "min_samples": 5}
    return clean_rule({**base, **kw})


def feed(e, r, t_from, t_to, fn, ref=None, repeat=0):
    """Alle 10 s einen Wert fn(t) liefern, Ereignisse sammeln."""
    ev = []
    t = t_from
    while t < t_to:
        vals = {7: {"value": fn(t), "error": None, "ts": t}}
        if ref is not None:
            vals[8] = {"value": ref(t), "error": None, "ts": t}
        ev += [(k, i) for k, _, i in e.tick([r], vals, {7, 8}, t, repeat)]
        t += 10
    return ev


def daily(t):
    """Normaler Tagesverlauf: 200 W nachts, 1000 W tagsüber, leichtes Rauschen je Tag."""
    h = (t % DAY) // 3600
    noise = ((t // DAY) % 5) * 10
    return (1000 if 8 <= h < 20 else 200) + noise


def test_clean_rule_defaults_und_fehler():
    r = rule()
    assert r["direction"] == "both" and r["k"] == 4 and r["slots"] == 2 and r["learn_days"] == 28
    c = clean_rule({"name": "WP", "vid": 1, "mode": "cycles"})
    assert c["slot_min"] == 60 and c["direction"] == "high"
    with pytest.raises(ValueError):
        clean_rule({"name": "x", "vid": 1, "slot_min": 7})
    with pytest.raises(ValueError):
        clean_rule({"name": "x", "vid": 1, "ref_vid": 1})
    with pytest.raises(ValueError):
        clean_rule({"name": "x", "vid": 1, "k": 0.5})
    assert clean_rule({"name": "x", "vid": 1, "mode": "cycles", "ref_vid": 3})["ref_vid"] is None


def test_robust():
    assert robust([1, 2, 3, 4, 100]) == (3, pytest.approx(1.4826))
    med, s = robust([5, 5, 5, 5, 9])
    assert med == 5 and s > 0     # MAD 0 -> Ersatzstreuung


def test_lernphase_dann_ausreisser_und_entwarnung():
    e, saved = mk_engine()
    r = rule()
    assert feed(e, r, T0, T0 + 6 * DAY, daily) == []          # 6 Tage lernen, nichts melden
    snap = e.snapshot([r], T0 + 6 * DAY)["a1"]
    assert snap["learn_pct"] == 100 and snap["status"] == "ok"
    # Tag 7: nachts 0–3 Uhr 900 W statt 200 W
    start = T0 + 6 * DAY
    bad = lambda t: 900 if (t - start) < 3 * 3600 else daily(t)
    ev = feed(e, r, start, start + 5 * 3600, bad)
    kinds = [k for k, _ in ev]
    assert kinds == ["come", "go"]                             # nach 2 Rastern melden, einmal entwarnen
    come = ev[0][1]
    assert come["q"] == 900 and come["med"] == pytest.approx(220, abs=25) and come["state"] == "anomal"
    assert saved["a1"]["prof"]                                 # Zustand wird gespeichert


def test_ein_raster_ausreisser_meldet_nicht():
    e, _ = mk_engine()
    r = rule()
    feed(e, r, T0, T0 + 6 * DAY, daily)
    start = T0 + 6 * DAY
    assert feed(e, r, start, start + 3 * 3600, lambda t: 900 if (t - start) < 3600 else daily(t)) == []


def test_richtung_nur_hoch():
    e, _ = mk_engine()
    r = rule(direction="high")
    feed(e, r, T0, T0 + 6 * DAY, daily)
    start = T0 + 6 * DAY
    assert feed(e, r, start, start + 4 * 3600, lambda t: 0) == []


def test_kein_spam_und_erinnerung():
    e, _ = mk_engine()
    r = rule()
    feed(e, r, T0, T0 + 6 * DAY, daily)
    start = T0 + 6 * DAY
    ev = feed(e, r, start, start + 6 * 3600, lambda t: 5000, repeat=3 * 3600)
    assert [k for k, _ in ev] == ["come", "repeat"]


def test_luecke_zaehlt_nicht():
    e, _ = mk_engine()
    r = rule()
    feed(e, r, T0, T0 + 6 * DAY, daily)
    start = T0 + 6 * DAY
    ev = []
    for t in range(start, start + 4 * 3600, 10):   # Verbindung gestoppt: keine Werte
        ev += e.tick([r], {}, set(), t)
    assert ev == []
    assert e.snapshot([r], start + 4 * 3600)["a1"]["status"] == "kein Wert"


def test_verhaeltnis_mit_bezug_ignoriert_wetter():
    """PV/Einstrahlung: trüber Tag ist normal, nur ein schwacher Wirkungsgrad ist auffällig."""
    e, _ = mk_engine()
    r = rule(name="PV", ref_vid=8, ref_min=50, direction="low")
    sun = lambda t: 800 if 9 <= (t % DAY) // 3600 < 16 else 0
    feed(e, r, T0, T0 + 6 * DAY, lambda t: 0.8 * sun(t), ref=sun)
    start = T0 + 6 * DAY
    cloudy = lambda t: sun(t) / 4
    assert feed(e, r, start, start + DAY, lambda t: 0.8 * cloudy(t), ref=cloudy) == []
    start += DAY
    ev = feed(e, r, start, start + DAY, lambda t: 0.4 * sun(t), ref=sun)
    assert [k for k, _ in ev][:1] == ["come"]
    assert ev[0][1]["q"] == pytest.approx(0.4)


def test_schaltspiele():
    e, _ = mk_engine()
    r = clean_rule({"id": "w1", "name": "WP taktet", "vid": 7, "mode": "cycles", "on_above": 100, "min_samples": 5})

    def run(t_from, t_to, period):
        ev = []
        for t in range(t_from, t_to, 10):
            on = (t // period) % 2 == 1
            e.observe(7, 2000.0 if on else 0.0, t)
            ev += [k for k, _, _ in e.tick([r], {7: {"value": 2000.0 if on else 0.0, "error": None, "ts": t}}, {7}, t)]
        return ev

    assert run(T0, T0 + 6 * DAY, 1800) == []                   # 1 Start/h normal
    start = T0 + 6 * DAY
    ev = run(start, start + 4 * 3600, 300)                     # 6 Starts/h
    assert ev == ["come"]
    prof = e.profile(r, start + 4 * 3600)
    assert prof["rows"][0][1] == 1 and prof["today"]


def test_profil_aenderung_lernt_neu():
    e, _ = mk_engine()
    r = rule()
    feed(e, r, T0, T0 + 2 * DAY, daily)
    assert e.state(r)["prof"]
    r2 = {**r, "slot_min": 30}
    assert e.state(r2)["prof"] == {}
    r3 = {**rule(), "k": 6, "name": "anders"}                  # nur Bewertung geändert: bleibt
    e2, _ = mk_engine()
    feed(e2, r, T0, T0 + DAY, daily)
    assert e2.state(r3)["prof"]


def test_zeitfenster():
    e, _ = mk_engine()
    r = rule(window_from="10:00", window_to="12:00")
    feed(e, r, T0, T0 + 6 * DAY, daily)
    start = T0 + 6 * DAY
    assert feed(e, r, start, start + 4 * 3600, lambda t: 5000) == []   # 0–4 Uhr außerhalb
    ev = feed(e, r, start + 4 * 3600, start + 14 * 3600, lambda t: 5000)
    assert [k for k, _ in ev] == ["come", "window"]


def test_aus_verlauf_anlernen():
    e, _ = mk_engine()
    r = rule()
    now = T0 + 10 * DAY + 1800
    series = [[(T0 + i * 3600) * 1000, daily(T0 + i * 3600)] for i in range(10 * 24)]
    n = e.learn_history(r, series, None, 3600, now)
    assert n == 240 and e.learn_pct(r, e.state(r)) == 100
    # Schaltspiele aus Minutenwerten (Maximum je Minute)
    rc = clean_rule({"id": "w1", "name": "WP", "vid": 7, "mode": "cycles", "on_above": 0.5})
    pts = [[(T0 + m * 60) * 1000, 1.0 if (m // 30) % 2 else 0.0] for m in range(3 * 24 * 60)]
    assert e.learn_history(rc, pts, None, 60, T0 + 3 * DAY + 10) == 72
    assert [v for _, v in e.state(rc)["prof"]["0:5"]] == [1.0, 1.0, 1.0]


def test_meldungstext():
    r = rule(ref_vid=8)
    t, b = message("come", r, {"q": 0.42, "med": 0.8, "th": 0.1}, "PV (Fronius)", "tower", "W", "Einstrahlung (Sensor)")
    assert "Nachtverbrauch" in t and "PV (Fronius) / Einstrahlung (Sensor): ungewöhnlicher Verlauf" in b and "0.42" in b
    t, b = message("go", rule(), {"q": 200.0, "med": 210.0, "th": 50.0, "minutes": 120}, "Haus", "tower", "W")
    assert "beendet" in t and "Dauer ca. 120 min" in b


def test_ungueltige_werte():
    assert anomaly._numval({"value": "abc", "error": None}) is None
    assert anomaly._numval({"value": True, "error": None}) == 1.0
    assert anomaly._numval({"value": 1.0, "error": "x"}) is None
    assert anomaly._on("ein", 0) is True and anomaly._on("x", 0) is None


# ---------------- API ----------------
@pytest.fixture()
def api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import apitokens, auth, main, store
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    store.db()
    admin = auth.create_user({"username": "admin", "pw_hash": auth.hash_pw("geheim123"), "role": "admin"})
    editor = auth.create_user({"username": "bea", "pw_hash": auth.hash_pw("geheim123"), "role": "bearbeiter"})
    cid = store.create_connection({"name": "WP", "type": "simulator", "enabled": False, "interval_s": 1,
                                   "measurement": "", "tags": {}, "params": {}})
    v1 = store.create_variable(cid, {"name": "Leistung", "params": {}, "unit": "W"})
    v2 = store.create_variable(cid, {"name": "Einstrahlung", "params": {}, "unit": "W/m²"})
    watch.monitor.anomaly.st.clear()
    ta, _ = apitokens.create(admin, "a", "write", 30)
    te, _ = apitokens.create(editor, "e", "write", 30)
    yield TestClient(main.app), {"Authorization": f"Bearer {ta}"}, {"Authorization": f"Bearer {te}"}, v1, v2, store
    store._db.close()
    store._db = None


def test_api_regeln(api):
    c, ha, he, v1, v2, store = api
    body = {"name": "PV schwach", "vid": v1, "ref_vid": v2, "ref_min": 50, "direction": "low"}
    assert c.post("/api/notify/anomalies", json=body, headers=he).status_code == 403   # nur Admin
    r = c.post("/api/notify/anomalies", json=body, headers=ha)
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    assert c.post("/api/notify/anomalies", json={**body, "vid": 99999}, headers=ha).status_code == 400
    assert c.post("/api/notify/anomalies", json={**body, "slot_min": 5}, headers=ha).status_code == 400
    n = c.get("/api/notify", headers=ha).json()
    assert n["anomalies"][0]["ref_vid"] == v2 and n["anomaly_state"][rid]["status"] == "lernt"
    p = c.get(f"/api/notify/anomalies/{rid}/profile", headers=ha).json()
    assert len(p["rows"]) == 24 and p["today"] == []
    assert c.post(f"/api/notify/anomalies/{rid}/learn", json={"target": 1}, headers=ha).status_code == 400
    assert c.post(f"/api/notify/anomalies/{rid}/reset", headers=ha).status_code == 200
    ex = store.export_all()
    assert ex["anomalies"][0]["ref"] == ["WP", "Leistung"] and ex["anomalies"][0]["ref2"] == ["WP", "Einstrahlung"]
    assert c.delete(f"/api/notify/anomalies/{rid}", headers=ha).status_code == 200
    assert c.get("/api/notify", headers=ha).json()["anomalies"] == []
    assert c.get("/api/notify/anomalies/xyz/profile", headers=ha).status_code == 404


def test_api_anlernen_aus_datenbank(api, monkeypatch):
    from app import targets as tmod
    c, ha, _, v1, v2, store = api
    calls = []

    class Fake(tmod.Target):
        type_id = "fake"
        supports_history = True

        def write(self, records):
            pass

        def history(self, measurement, connection, fields, start, end, bucket_s, agg="mean"):
            calls.append((measurement, connection, tuple(fields), bucket_s, agg))
            t = int(start // bucket_s + 1) * bucket_s
            out = []
            while t < end:
                out.append([t * 1000, 0.8 * 500 if fields[0] == "Leistung" else 500])
                t += bucket_s
            return {fields[0]: out}

    monkeypatch.setitem(tmod.TARGET_TYPES, "fake", Fake)
    tid = store.create_target({"name": "F", "type": "fake", "enabled": False, "params": {}})
    rid = c.post("/api/notify/anomalies", json={"name": "PV", "vid": v1, "ref_vid": v2, "learn_days": 7},
                 headers=ha).json()["id"]
    r = c.post(f"/api/notify/anomalies/{rid}/learn", json={"target": tid}, headers=ha)
    assert r.status_code == 200, r.text
    assert r.json()["learn_pct"] == 100 and r.json()["samples"] >= 6 * 24
    assert calls[0] == ("WP", "WP", ("Leistung",), 3600, "mean") and calls[-1][2] == ("Einstrahlung",)
    p = c.get(f"/api/notify/anomalies/{rid}/profile", headers=ha).json()
    assert p["rows"][12][1] == pytest.approx(0.8)


def test_regel_id_nur_buchstaben_und_ziffern():
    """IDs aus einer Importdatei dürfen keine Pfadzeichen tragen (sie stehen in API-Adressen)."""
    from app.alarms import clean_rule as clean_alarm
    for bad in ("../alarms/x", "a/b", "a b", "x" * 17, "<img>", ""):
        a = clean_rule({"id": bad, "name": "x", "vid": 1})
        b = clean_alarm({"id": bad, "name": "x", "vid": 1, "op": ">", "limit": 1})
        for rid in (a["id"], b["id"]):
            assert rid != bad and rid.isalnum() and len(rid) == 8
    assert clean_rule({"id": "0123abcd", "name": "x", "vid": 1})["id"] == "0123abcd"
    assert clean_alarm({"id": "r1", "name": "x", "vid": 1, "op": ">", "limit": 1})["id"] == "r1"
