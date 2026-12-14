"""Tests für json_path() – auch Schlüssel mit Punkten (OBIS-Kennzahlen).

Ausführen:  python -m pytest tests   (oder einfach: python tests/test_json_path.py)
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.plugins.mqtt import _leaves, json_path, parse_payload  # noqa: E402

# Nachricht des AMIS-Lesers (Netz OÖ), Topic amis/data
AMIS = {"time": 1797162992, "1.8.0": 52818041, "2.8.0": 814564, "3.8.1": 3392843,
        "4.8.1": 7595837, "1.7.0": 995, "2.7.0": 0, "3.7.0": 95, "4.7.0": 249,
        "1.128.0": 0, "saldo": 995, "serialnumber": "3511D01767004312"}


def test_bisherige_pfade():
    doc = {"ENERGY": {"Power": 12, "Total": 3.5}, "sensors": [{"value": 1}, {"value": 2}],
           "data": [[1, 2], [3, 4]]}
    assert json_path(doc, "ENERGY.Power") == 12
    assert json_path(doc, "sensors[1].value") == 2
    assert json_path(doc, "data[1][0]") == 3
    assert json_path(doc, "") is doc


def test_obis_schluessel_oben():
    assert json_path(AMIS, "1.8.0") == 52818041
    assert json_path(AMIS, "2.7.0") == 0
    assert json_path(AMIS, "1.128.0") == 0
    assert json_path(AMIS, "saldo") == 995


def test_obis_schluessel_verschachtelt():
    doc = {"SML": {"1.8.0": 1.5, "Power": 7}, "meters": [{"2.8.0": 9}]}
    assert json_path(doc, "SML.1.8.0") == 1.5
    assert json_path(doc, "SML.Power") == 7
    assert json_path(doc, "meters[0].2.8.0") == 9


def test_fehlender_schluessel():
    try:
        json_path(AMIS, "9.9.9")
    except KeyError:
        pass
    else:
        raise AssertionError("KeyError erwartet")


def test_suchen_und_lesen_passen_zusammen():
    # Jeder Pfad, den „Variablen suchen“ anbietet, muss sich auch lesen lassen
    for path, val in _leaves(AMIS):
        assert json_path(AMIS, path) == val
    assert parse_payload(json.dumps(AMIS).encode(), "1.8.0", "zahl") == 52818041.0


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
