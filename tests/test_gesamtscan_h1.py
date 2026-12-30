"""H1 aus dem Gesamtscan vom 30.12.2026: serielle Schnittstelle nimmt keine pyserial-URLs."""
import pytest

from app import diag
from app.plugins import REGISTRY, load_plugins, modbus_rtu, sml_d0
from app.plugins.base import serial_device


@pytest.mark.parametrize("name", ["/dev/ttyUSB0", "/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_A5-if00-port0", "COM3",
                                  "com12", r"\\.\COM12", " /dev/ttyAMA0 ", "", None])
def test_geraetenamen_erlaubt(name):
    assert serial_device(name) == (name or "").strip()


@pytest.mark.parametrize("name", ["spy:///dev/null?file=/tmp/x", "SPY://COM3?file=C:/x", "socket://h:1", "rfc2217://h:1",
                                  "loop://", "alt:///dev/ttyUSB0?class=x", "/data/collector.db", "/dev/../data/collector.db",
                                  "/dev/ttyUSB0?file=/x", "/dev/", "collector.db", "COM3\n/x", "hwgrep://USB"])
def test_alles_andere_abgelehnt(name):
    with pytest.raises(ValueError):
        serial_device(name)


@pytest.mark.parametrize("cls", [modbus_rtu.ModbusRtuPlugin, sml_d0.SmlD0Plugin])
def test_spy_leert_keine_datei(cls, tmp_path):
    f = tmp_path / "wichtig.db"
    f.write_text("Inhalt")
    p = cls({"serial_port": f"spy:///dev/null?file={f}", "timeout": 0.1})
    with pytest.raises(ValueError, match="Schnittstelle"):
        p.connect()
    p.disconnect()
    assert f.read_text() == "Inhalt"


def test_diagnose_verraet_keine_pfade(tmp_path):
    """Vorhandene und fehlende Pfade außerhalb von /dev ergeben dieselbe Antwort."""
    load_plugins()
    assert "sml_d0" in REGISTRY
    da, weg = tmp_path / "da", tmp_path / "weg"
    da.write_text("x")
    res = []
    for f in (da, weg):
        out = diag.run_test({"id": 1, "type": "sml_d0", "params": {"serial_port": str(f)}}, [])
        res.append([(s["key"], s["status"], s.get("detail")) for s in out["steps"]])
        assert not any(s[0] == "serial" for s in res[-1])
    assert res[0] == res[1]
