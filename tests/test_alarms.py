"""Tests für die Grenzwert-Alarme (app/alarms.py).

Ausführen:  python -m pytest tests
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.alarms import AlarmEngine, clean_rule, in_window, message  # noqa: E402


def rule(**kw):
    base = {"id": "r1", "name": "PV aus", "vid": 7, "op": "<", "limit": 50, "hyst": 10, "delay_min": 1}
    return clean_rule({**base, **kw})


def run(eng, r, val, t, minute=720, running=True, repeat=0):
    vals = {7: {"value": val, "error": None, "ts": t}} if val is not None else {}
    return [e[0] for e in eng.evaluate([r], vals, {7} if running else set(), t, minute, repeat)]


def test_verzoegerung_und_hysterese():
    e, r = AlarmEngine(), rule()
    assert run(e, r, 10, 0) == []          # Bedingung neu, Verzögerung läuft
    assert run(e, r, 10, 30) == []
    assert run(e, r, 10, 60) == ["come"]
    assert run(e, r, 10, 70) == []         # kein Spam
    assert run(e, r, 55, 80) == []         # 55 < 50+10: noch Alarm (Hysterese)
    assert run(e, r, 61, 90) == ["go"]


def test_kurzer_aussetzer_meldet_nichts():
    e, r = AlarmEngine(), rule()
    run(e, r, 10, 0)
    assert run(e, r, 100, 30) == []
    assert run(e, r, 10, 40) == []
    assert run(e, r, 10, 90) == []         # Verzögerung beginnt bei 40 neu
    assert run(e, r, 10, 100) == ["come"]


def test_erinnerung():
    e, r = AlarmEngine(), rule(delay_min=0)
    assert run(e, r, 0, 0, repeat=3600) == ["come"]
    assert run(e, r, 0, 1800, repeat=3600) == []
    assert run(e, r, 0, 3600, repeat=3600) == ["repeat"]


def test_zeitfenster_ueber_mitternacht():
    r = rule(window_from="22:00", window_to="06:00")
    assert in_window(r, 23 * 60) and in_window(r, 5 * 60) and not in_window(r, 12 * 60)


def test_zeitfenster_endet():
    e, r = AlarmEngine(), rule(delay_min=0, window_from="08:00", window_to="18:00")
    assert run(e, r, 0, 0, minute=17 * 60) == ["come"]
    assert run(e, r, 0, 10, minute=18 * 60) == ["window"]
    assert run(e, r, 0, 20, minute=19 * 60) == []


def test_kein_wert_und_gestoppt_aendern_nichts():
    e, r = AlarmEngine(), rule(delay_min=0)
    assert run(e, r, 0, 0) == ["come"]
    assert run(e, r, None, 10) == []
    assert run(e, r, 100, 20, running=False) == []
    assert run(e, r, 100, 30) == ["go"]


def test_stale():
    e, r = AlarmEngine(), rule(op="stale", delay_min=5)
    e.evaluate([r], {7: {"value": 1, "error": None, "ts": 0}}, {7}, 0, 720)
    assert [x[0] for x in e.evaluate([r], {7: {"value": 1, "error": None, "ts": 0}}, {7}, 299, 720)] == []
    assert [x[0] for x in e.evaluate([r], {7: {"value": 1, "error": None, "ts": 0}}, {7}, 300, 720)] == ["come"]
    assert [x[0] for x in e.evaluate([r], {7: {"value": 2, "error": None, "ts": 310}}, {7}, 310, 720)] == ["go"]


def test_gleich_text_und_bool():
    e = AlarmEngine()
    r = rule(op="=", limit="Fehler", hyst=0, delay_min=0)
    assert run(e, r, "Fehler", 0) == ["come"]
    r2 = rule(id="r2", op="!=", limit="1", delay_min=0)
    assert [x[0] for x in e.evaluate([r2], {7: {"value": True, "ts": 0}}, {7}, 0, 720)] == []


def test_neustart_meldet_offenen_alarm_nicht_erneut():
    e, r = AlarmEngine({"r1": 100}), rule(delay_min=0)
    assert run(e, r, 0, 200) == []
    assert run(e, r, 100, 210) == ["go"]


@pytest.mark.parametrize("bad", [{"name": ""}, {"op": "~"}, {"limit": "abc"}, {"hyst": -1},
                                 {"window_from": "25:00", "window_to": "06:00"}, {"op": "stale", "delay_min": 0}])
def test_ungueltige_regeln(bad):
    with pytest.raises(ValueError):
        rule(**bad)


def test_meldetext():
    t, b = message("come", rule(), 12.5, "PV-Leistung", "tower")
    assert "PV aus" in t and "PV-Leistung = 12.5 (Bedingung: < 50 (Hysterese 10))" in b
