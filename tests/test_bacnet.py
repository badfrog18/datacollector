"""BACnet/IP-Plugin gegen ein BACpypes3-Testgerät auf 127.0.0.1."""
import argparse
import asyncio
import socket
import threading

import pytest

pytest.importorskip("bacpypes3")

from app.plugins.bacnet import BacnetPlugin, device_address, parse_object  # noqa: E402


def _free_udp_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Server:
    """Kleines BACnet-Gerät (Device 1234) mit einigen Objekten in eigenem Thread."""

    def __init__(self, rpm=True):
        self.port = _free_udp_port()
        self.rpm = rpm
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        from bacpypes3.app import Application
        from bacpypes3.local.analog import AnalogInputObject, AnalogValueObject
        from bacpypes3.local.binary import BinaryValueObject
        from bacpypes3.local.multistate import MultiStateValueObject
        asyncio.set_event_loop(self.loop)

        async def start():
            ns = argparse.Namespace(name="Testgeraet", instance=1234, vendoridentifier=999,
                                    address=f"127.0.0.1/8:{self.port}", network=0, foreign=None, ttl=30, bbmd=None)
            app = Application.from_args(ns)
            app.add_object(AnalogValueObject(objectIdentifier=("analog-value", 1), objectName="Raum Temp",
                                             presentValue=21.5, units="degreesCelsius", description="Büro"))
            app.add_object(AnalogInputObject(objectIdentifier=("analog-input", 2), objectName="Leistung",
                                             presentValue=1234.0, units="kilowatts"))
            app.add_object(BinaryValueObject(objectIdentifier=("binary-value", 3), objectName="Pumpe",
                                             presentValue="active"))
            app.add_object(MultiStateValueObject(objectIdentifier=("multi-state-value", 4), objectName="Stufe",
                                                 presentValue=2, numberOfStates=3))
            if not self.rpm:
                app.do_ReadPropertyMultipleRequest = None
            self.app = app
            await asyncio.sleep(0.05)
        self.loop.run_until_complete(start())
        self.ready.set()
        self.loop.run_forever()
        self.app.close()

    def __enter__(self):
        self.thread.start()
        assert self.ready.wait(10)
        return self

    def __exit__(self, *a):
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)


def _vars(*specs):
    return [{"id": i + 1, "name": f"v{i}", **s} for i, s in enumerate(specs)]


def test_parse_object():
    assert parse_object("AI1") == "analog-input,1"
    assert parse_object("av:3") == "analog-value,3"
    assert parse_object("binary-input,7") == "binary-input,7"
    assert parse_object("MSV 2") == "multi-state-value,2"
    assert parse_object("0,5") == "analog-input,5"
    for bad in ("", "AI", "x,", "AI99999999"):
        with pytest.raises(ValueError):
            parse_object(bad)


def test_device_address():
    assert device_address({"host": "10.0.0.5"}) == "10.0.0.5:47808"
    assert device_address({"host": "10.0.0.5", "port": 47809, "route": "2001:5"}) == "2001:5@10.0.0.5:47809"
    with pytest.raises(ValueError):
        device_address({"host": "10.0.0.5", "route": "abc"})
    with pytest.raises(ValueError):
        device_address({"host": ""})


def test_validate_variable():
    BacnetPlugin.validate_variable({"object": "AV1", "property": "present-value", "index": ""})
    with pytest.raises(ValueError):
        BacnetPlugin.validate_variable({"object": "AV1", "property": "present value"})
    with pytest.raises(ValueError):
        BacnetPlugin.validate_variable({"object": "AV1", "index": "-1"})


@pytest.mark.parametrize("rpm", [True, False])
def test_read_and_browse(rpm):
    with Server(rpm=rpm) as srv:
        p = BacnetPlugin({"host": "127.0.0.1", "port": srv.port, "timeout": 1})
        p.connect()
        try:
            assert p.dev_id == 1234          # per Who-Is ermittelt
            assert p.info()["Name"] == "Testgeraet"
            res = p.read(_vars({"object": "AV1"}, {"object": "analog-input,2"}, {"object": "BV3"},
                               {"object": "MSV4"}, {"object": "AV99"}, {"object": "AV1", "property": "units"},
                               {"object": "AV1", "property": "status-flags"}, {"object": "quatsch"}))
            assert res[1] == pytest.approx(21.5)
            assert res[2] == pytest.approx(1234.0)
            assert res[3] == 1
            assert res[4] == 2
            assert isinstance(res[5], KeyError) and "nicht vorhanden" in str(res[5])
            assert res[6] == 62                # degrees-celsius
            assert res[7] == 0
            assert isinstance(res[8], ValueError)
            assert p.rpm_ok is rpm
            items = p.browse()
            by = {i["params"]["object"]: i for i in items}
            assert set(by) == {"analog-value,1", "analog-input,2", "binary-value,3", "multi-state-value,4"}
            assert by["analog-value,1"]["label"] == "Raum Temp (°C) – Büro"
            assert by["analog-value,1"]["name"] == "Raum_Temp"
            assert by["analog-input,2"]["label"] == "Leistung (kW)"
        finally:
            p.disconnect()


def test_fixed_device_id_and_timeout():
    with Server() as srv:
        p = BacnetPlugin({"host": "127.0.0.1", "port": srv.port, "device_id": "1234", "rpm": 1, "timeout": 1})
        p.connect()
        try:
            assert p.read(_vars({"object": "AV1"}))[1] == pytest.approx(21.5)
        finally:
            p.disconnect()
    # kein Gerät: verständlicher Timeout statt Hänger
    p = BacnetPlugin({"host": "127.0.0.1", "port": _free_udp_port(), "timeout": 0.5})
    with pytest.raises(TimeoutError):
        p.connect()
    assert p.loop is None
