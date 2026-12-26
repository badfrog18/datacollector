"""OPC UA: Durchsuchen und Lesen gegen einen echten asyncua-Server auf 127.0.0.1.

Mit Attrappen fiel nicht auf, dass asyncua 3.0 in get_node() keine Texte mehr annimmt."""
import socket

import pytest

pytest.importorskip("asyncua")

from app.plugins import opcua  # noqa: E402


@pytest.fixture(scope="module")
def server():
    from asyncua.sync import Server
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = Server()
    url = f"opc.tcp://127.0.0.1:{port}/test"
    srv.set_endpoint(url)
    ns = srv.register_namespace("test")
    obj = srv.nodes.objects.add_object(ns, "Öltank")
    ids = {"temp": obj.add_variable(ns, "Temp", 21.5).nodeid.to_string(),
           "an": obj.add_variable(ns, "An", True).nodeid.to_string(),
           "ordner": obj.nodeid.to_string()}
    srv.start()
    yield url, ids
    srv.stop()


def _plugin(url, **params):
    p = opcua.OpcUaPlugin({"endpoint": url, **params})
    p.connect()
    return p


def test_read(server):
    url, ids = server
    p = _plugin(url)
    try:
        r = p.read([{"id": 1, "node_id": ids["temp"]}, {"id": 2, "node_id": ids["an"]},
                    {"id": 3, "node_id": "ns=2;i=99999"}, {"id": 4, "node_id": "kaputt"}, {"id": 5, "node_id": ""}])
    finally:
        p.disconnect()
    assert r[1] == 21.5 and r[2] is True
    # Ein falscher Knoten darf die übrigen nicht verhindern
    assert "BadNodeIdUnknown" in str(r[3])
    assert "Ungültige NodeId" in str(r[4])
    assert "NodeId fehlt" in str(r[5])


def test_nicht_uebertragbare_nodeid_bremst_die_anderen_nicht(server, monkeypatch):
    """ns über 65535 lässt sich nicht kodieren. Nur diese Variable fällt aus, die übrigen kommen gesammelt."""
    url, ids = server
    p = _plugin(url)
    try:
        calls = []
        real = p.client.read_attributes
        monkeypatch.setattr(p.client, "read_attributes", lambda n: calls.append(len(n)) or real(n))
        monkeypatch.setattr(p.client, "check_connection", lambda: pytest.fail("Sammelabfrage gescheitert"))
        r = p.read([{"id": 1, "node_id": ids["temp"]}, {"id": 2, "node_id": "ns=70000;s=x"},
                    {"id": 3, "node_id": "ns=2;i=99999999999"}, {"id": 4, "node_id": ids["an"]}])
    finally:
        p.disconnect()
    assert calls == [2] and r[1] == 21.5 and r[4] is True
    assert "Ungültige NodeId" in str(r[2]) and "Ungültige NodeId" in str(r[3])


def test_browse(server):
    url, ids = server
    p = _plugin(url)
    try:
        found = {i["name"]: i["params"]["node_id"] for i in p.browse()}
    finally:
        p.disconnect()
    assert found["Öltank.Temp"] == ids["temp"] and found["Öltank.An"] == ids["an"]


def test_browse_start(server):
    """„Suchen ab NodeId“ kommt als Text aus der Konfiguration."""
    url, ids = server
    p = _plugin(url, browse_start=ids["ordner"])
    try:
        assert {i["name"] for i in p.browse()} == {"Temp", "An"}
    finally:
        p.disconnect()
