"""Tests für die Verbrauchsberichte (app/report.py).

Ausführen:  python -m pytest tests
"""
import os
import sys
import time
from datetime import date, datetime

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import notify, report, store  # noqa: E402

H = 3600


class FakeTarget:
    """Zähler E steigt um 1 je Stunde, T (Temperatur) = Stunde des Tages, min = -1, max = +1."""
    supports_history = True
    calls = []

    def __init__(self, params):
        self.params = params

    def history(self, measurement, connection, fields, start, end, bucket_s, agg="mean"):
        FakeTarget.calls.append((measurement, connection, tuple(fields), agg))
        out = {}
        t0 = int(start // H) * H
        for f in fields:
            pts = []
            for t in range(t0, int(end) + 1, H):
                if f == "E":
                    pts.append([t * 1000, float(t // H - T_BASE)])
                elif f == "T":
                    v = float(datetime.fromtimestamp(t).hour)
                    pts.append([t * 1000, v + {"mean": 0, "min": -1, "max": 1}[agg]])
            out[f] = pts
        return out

    def close(self):
        pass


T_BASE = 0


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Vienna")
    time.tzset()
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    store.db()
    tid = store.create_target({"name": "Influx", "type": "fake", "enabled": True, "params": {}})
    cid = store.create_connection({"name": "Zähler", "type": "simulator", "params": {}})
    e = store.create_variable(cid, {"name": "E", "params": {}, "meter": {"kind": "strom_bezug", "unit": "kWh"}})
    t = store.create_variable(cid, {"name": "T", "params": {}})
    yield {"target": tid, "E": e, "T": t}
    if store._db is not None:
        store._db.close()
    store._db = None
    monkeypatch.delenv("TZ")
    time.tzset()


def _rep(ids, kind="monat", **kw):
    return {"id": "abcd1234", "name": "Strom", "enabled": True, "target": ids["target"], "items": [ids["E"], ids["T"]],
            "kind": kind, "send": False, "hour": 6, "formats": ["pdf", "csv"], "channels": [], "lang": "", **kw}


def test_perioden():
    assert report.period("woche", date(2026, 12, 16))[0] == datetime(2026, 12, 14)
    assert report.period("monat", date(2026, 12, 31)) == (datetime(2026, 12, 1), datetime(2027, 1, 1))
    assert report.period("jahr", date(2026, 3, 1)) == (datetime(2026, 1, 1), datetime(2027, 1, 1))
    now = datetime(2026, 12, 14, 12).timestamp()
    assert report.last_completed("tag", now) == (datetime(2026, 12, 13), datetime(2026, 12, 14))
    assert report.last_completed("monat", now) == (datetime(2026, 11, 1), datetime(2026, 12, 1))
    assert report.last_completed("woche", now)[0] == datetime(2026, 12, 7)


def test_faelligkeit():
    rep = {"enabled": True, "send": True, "kind": "tag", "hour": 6}
    armed = datetime(2026, 12, 1).timestamp()
    st = {"armed": armed}
    assert report.due(rep, st, datetime(2026, 12, 14, 5, 59).timestamp()) is None          # vor der Sendezeit
    assert report.due(rep, st, datetime(2026, 12, 14, 6, 0).timestamp()) == (datetime(2026, 12, 13), datetime(2026, 12, 14))
    assert report.due(rep, {**st, "sent": "tag:2026-12-13"}, datetime(2026, 12, 14, 7).timestamp()) is None
    # neu angelegt nach der heutigen Sendezeit -> nicht nachsenden, erst morgen
    assert report.due(rep, {"armed": datetime(2026, 12, 14, 9).timestamp()}, datetime(2026, 12, 14, 10).timestamp()) is None
    retry = {**st, "retry_at": datetime(2026, 12, 14, 8).timestamp(), "fail_key": "tag:2026-12-13"}
    assert report.due(rep, retry, datetime(2026, 12, 14, 7).timestamp()) is None
    assert report.due(rep, retry, datetime(2026, 12, 14, 8).timestamp()) is not None
    # Wartezeit eines alten Zeitraums hält den neuen nicht auf
    assert report.due(rep, {**retry, "fail_key": "tag:2026-12-12"}, datetime(2026, 12, 14, 7).timestamp()) is not None
    assert report.due({**rep, "send": False}, st, datetime(2026, 12, 14, 7).timestamp()) is None


def test_clean():
    ok = report.clean({"name": " A ", "target": 1, "items": [3, "3", 4, 99], "kind": "woche", "formats": ["csv", "x"],
                       "channels": ["c1", "zz"], "hour": "7"}, {3, 4}, {1}, {"c1"}, {"de", "en"})
    assert ok["name"] == "A" and ok["items"] == [3, 4] and ok["formats"] == ["csv"] and ok["channels"] == ["c1"] and ok["hour"] == 7
    for bad in ({"items": []}, {"target": 2}, {"kind": "x"}, {"formats": []}, {"hour": 24}, {"name": ""}, {"lang": "xx"}):
        with pytest.raises(ValueError):
            report.clean({**{"name": "A", "target": 1, "items": [3], "formats": ["pdf"]}, **bad}, {3}, {1}, set(), {"de"})


def test_monatsbericht(db):
    global T_BASE
    T_BASE = int(datetime(2026, 10, 1).timestamp()) // H
    a, b = report.period("monat", date(2026, 11, 5))
    data = report.build(_rep(db), a, b, now=datetime(2026, 12, 14).timestamp(), target_types={"fake": FakeTarget})
    assert len(data["rows"]) == 31                       # 30 Tage im November + Ende
    e, t = data["items"]
    assert e["rows"][0] == 24 and e["unit"] == "kWh"
    assert e["total"] == 30 * 24
    assert t["min"] == -1 and t["max"] == 24 and abs(t["mean"] - 11.5) < 1e-9
    csv = report.to_csv(data, "de").decode("utf-8-sig").splitlines()
    assert csv[0].startswith("Zeitraum;Zähler/E Verbrauch [kWh];Zähler/T Ø")
    assert csv[1].startswith("01.11.2026;24;11,5;-1;24")
    assert csv[-1].startswith("Summe / Ø;720;11,5")
    en = report.to_csv(data, "en").decode("utf-8-sig").splitlines()
    assert en[1].startswith("2026-11-01,24,11.5,-1,24")
    pdf = report.to_pdf(data, "de", "0.0.0")
    assert pdf[:5] == b"%PDF-" and len(pdf) > 5000
    assert report.filename(data, "pdf", "de") == "Bericht_Strom_2026-11.pdf"


def test_tagesbericht_zeitumstellung(db):
    global T_BASE
    T_BASE = int(datetime(2026, 10, 20).timestamp()) // H
    a, b = report.period("tag", date(2026, 10, 25))      # 25 Stunden (Ende der Sommerzeit)
    data = report.build(_rep(db, "tag"), a, b, now=datetime(2026, 12, 14).timestamp(), target_types={"fake": FakeTarget})
    assert len(data["rows"]) == 26
    assert data["items"][0]["total"] == 25
    assert report.to_pdf(data, "pl")[:5] == b"%PDF-"


def test_laufender_zeitraum(db):
    global T_BASE
    T_BASE = int(datetime(2026, 12, 1).timestamp()) // H
    a, b = report.period("monat", date(2026, 12, 14))
    now = datetime(2026, 12, 14, 12).timestamp()
    data = report.build(_rep(db), a, b, now=now, target_types={"fake": FakeTarget})
    assert data["partial"]
    e = data["items"][0]
    assert e["rows"][14] is None and e["rows"][13] == 13    # heute bis 12 Uhr (Raster-Höchstwert), morgen noch leer
    assert "noch nicht abgeschlossen" not in report.to_csv(data).decode()


def test_csv_keine_formeln(db):
    global T_BASE
    T_BASE = 0
    a, b = report.period("tag", date(2026, 12, 1))
    store.db().execute("UPDATE connections SET name='=HYPERLINK(1)'")
    store.db().commit()
    data = report.build(_rep(db, "tag"), a, b, now=datetime(2026, 12, 14).timestamp(), target_types={"fake": FakeTarget})
    assert report.to_csv(data).decode("utf-8-sig").splitlines()[0].split(";")[1].startswith("'=HYPERLINK")


def test_senden_mit_anhang(db, monkeypatch):
    global T_BASE
    T_BASE = int(datetime(2026, 11, 1).timestamp()) // H
    store.set_setting("notify", {"channels": [{"id": "c1", "name": "Mail", "type": "email", "enabled": True, "params": {}},
                                              {"id": "c2", "name": "Gotify", "type": "gotify", "enabled": True, "params": {}}],
                                 "lang": "en"})
    sent = {}

    def fake_send(chans, title, body, attach=None, translate=True):
        sent.update(chans=[c["id"] for c in chans], title=title, body=body, translate=translate,
                    files={os.path.basename(p): open(p, "rb").read()[:5] for p in attach})
        return {c["name"]: "ok" for c in chans}
    monkeypatch.setattr(notify, "send", fake_send)
    import app.targets as targets_mod
    monkeypatch.setattr(targets_mod, "TARGET_TYPES", {"fake": FakeTarget})
    rep = _rep(db, "tag", send=True, channels=["c1"])
    report.upsert(rep)
    # beim Anlegen scharf geschaltet -> der Tag davor wird nicht mehr gesendet
    st = report.state(rep["id"])
    assert st["armed"] > 0
    report._set_state(rep["id"], armed=0)
    report.run_due(now=datetime(2026, 11, 3, 6, 5).timestamp())
    assert sent["chans"] == ["c1"] and not sent["translate"]
    assert set(sent["files"]) == {"Report_Strom_2026-11-02.pdf", "Report_Strom_2026-11-02.csv"}
    assert sent["files"]["Report_Strom_2026-11-02.pdf"] == b"%PDF-"
    assert "Zähler/E: 24 kWh" in sent["body"]
    assert report.state(rep["id"])["sent"] == "tag:2026-11-02"
    sent.clear()
    report.run_due(now=datetime(2026, 11, 3, 7).timestamp())
    assert not sent                                          # nicht doppelt


def test_fehler_wiederholung(db, monkeypatch):
    store.set_setting("notify", {"channels": []})
    rep = _rep(db, "tag", send=True)
    report.upsert(rep)
    report._set_state(rep["id"], armed=0)
    now = datetime(2026, 11, 3, 6, 5).timestamp()
    report.run_due(now=now)
    st = report.state(rep["id"])
    assert "kanal" in st["error"] and st["tries"] == 1 and st["retry_at"] >= time.time() + 800


def test_export_import(db):
    report.upsert(_rep(db))
    exp = store.export_all()
    assert exp["reports"][0]["refs"] == [["Zähler", "E"], ["Zähler", "T"]]
    store.set_setting("reports", {"items": []})
    store.import_all(exp)
    imp = report.get_reports()
    assert len(imp) == 1 and len(imp[0]["items"]) == 2 and imp[0]["items"] != [db["E"], db["T"]]


def test_selbsttest():
    assert report.selftest() > 1000
