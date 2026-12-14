"""Verbindungstest: Fehler einordnen, Geheimnisse entfernen, Ziel aus den Parametern bestimmen."""
import socket

import pytest

from app import diag
from app.plugins import REGISTRY, load_plugins


@pytest.fixture(scope="module", autouse=True)
def plugins():
    load_plugins()


@pytest.mark.parametrize("exc,kind", [
    (OSError(113, "No route to host"), "hostunreach"),
    (ConnectionRefusedError(111, "Connection refused"), "refused"),
    (socket.gaierror(-2, "Name or service not known"), "dns"),
    (TimeoutError("timed out"), "timeout"),
    (ConnectionResetError(104, "Connection reset by peer"), "reset"),
    (PermissionError("401 Unauthorized"), "auth"),
])
def test_classify(exc, kind):
    assert diag.classify(exc) == kind


def test_classify_wrapped():
    # wie requests/urllib3: eigentlicher OSError steckt in __cause__
    try:
        try:
            raise OSError(113, "No route to host")
        except OSError as inner:
            raise RuntimeError("HTTPConnectionPool: Max retries exceeded") from inner
    except RuntimeError as e:
        assert diag.classify(e) == "hostunreach"


def test_redact():
    s = diag.redact("http://1.2.3.4/cm?user=admin&password=geheim&cmnd=Status http://u:pw@host/x token=abc")
    assert "geheim" not in s and "pw@" not in s and "abc" not in s
    assert "user=admin" in s


@pytest.mark.parametrize("typ,params,expect", [
    ("modbus_tcp", {"host": "192.168.1.5"}, ("192.168.1.5", 502, "tcp")),
    ("shelly", {"host": "http://10.0.0.7:8080"}, ("10.0.0.7", 8080, "tcp")),
    ("tasmota", {"host": "10.0.0.8"}, ("10.0.0.8", 80, "tcp")),
    ("homeassistant", {"url": "https://ha.example"}, ("ha.example", 443, "tcp")),
    ("opcua", {"endpoint": "opc.tcp://plc:4841"}, ("plc", 4841, "tcp")),
    ("snmp", {"host": "10.0.0.1"}, ("10.0.0.1", 161, "udp")),
    ("keba", {"host": "10.0.0.2"}, ("10.0.0.2", 7090, "udp")),
])
def test_endpoint(typ, params, expect):
    ep = REGISTRY[typ](params).endpoint()
    assert (ep["host"], ep["port"], ep["transport"]) == expect


def test_endpoint_serial_and_none():
    assert REGISTRY["modbus_rtu"]({"serial_port": "/dev/ttyUSB0"}).endpoint() == {"serial": "/dev/ttyUSB0"}
    assert REGISTRY["simulator"]({}).endpoint() is None


def test_run_test_refused_stops_early():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    port = srv.getsockname()[1]
    srv.close()  # Port ist jetzt sicher zu
    r = diag.run_test({"type": "modbus_tcp", "params": {"host": "127.0.0.1", "port": port}}, [])
    st = {s["key"]: s["status"] for s in r["steps"]}
    assert st["port"] == "fail" and st["handshake"] == "skip" and not r["ok"]
