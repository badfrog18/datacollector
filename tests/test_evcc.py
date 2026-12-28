"""evcc: fehlende Ladespannung ist „kein Wert“, falsche Pfade bleiben Fehler."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.plugins.http_sources import EvccPlugin  # noqa: E402


def _read(state, *paths):
    p = EvccPlugin({"url": "http://evcc"})
    p._state = lambda: state
    return p.read([{"id": i, "json_path": path} for i, path in enumerate(paths)])


def test_missing_charge_voltage_is_no_error():
    state = {"loadpoints": [{"chargePower": 0}]}
    assert _read(state, "loadpoints[0].chargeVoltages[0]", "loadpoints[0].chargePower") == {1: 0}


def test_charge_voltage_is_read_when_present():
    state = {"loadpoints": [{"chargeVoltages": [231.5, 232, 233]}]}
    assert _read(state, "loadpoints[0].chargeVoltages[2]") == {0: 233}


def test_wrong_paths_stay_errors():
    state = {"loadpoints": [{"chargePower": 0}]}
    out = _read(state, "loadpoints[0].chargeVoltage[0]", "loadpoints[1].chargeVoltages[0]",
                "loadpoints[0].chargePowr", "chargeVoltages[0]", "loadpoints[0].chargeVoltages[7]")
    assert len(out) == 5 and all(isinstance(v, Exception) for v in out.values())
