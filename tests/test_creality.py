"""Creality-Plugin gegen einen nachgebildeten Drucker (WebSocket auf einem freien Port).

Die Nachbildung verhält sich wie in Community-Mitschnitten beschrieben: voller Zustand auf
ReqPrinterPara, danach Delta-Telegramme, Zahlen teils als Text, Herzschlag "heart_beat" -> "ok".
"""
import json
import threading
import time

import pytest

pytest.importorskip("websockets")
from websockets.sync.server import serve  # noqa: E402

from app.plugins.creality import CrealityPlugin, derive_status, value_of  # noqa: E402

FULL = {
    "model": "F012", "hostname": "K2Pro-1234", "modelVersion": "printer hw ver:;printer sw ver:;DWIN hw ver:CR0CN200400C10;DWIN sw ver:1.1.6.7;",
    "nozzleTemp": "219.85", "targetNozzleTemp": 220, "bedTemp0": 59.9, "targetBedTemp0": 60,
    "boxTemp": 35, "targetBoxTemp": 40, "state": 1, "deviceState": 1,
    "printFileName": "/mnt/UDISK/printer_data/gcodes/benchy.gcode", "printProgress": 42, "printLeftTime": 1800,
    "printJobTime": 1300, "layer": 50, "TotalLayer": 120, "modelFanPct": 100, "caseFanPct": 30,
    "auxiliaryFanPct": 0, "err": {"errcode": 0, "key": 0}, "curPosition": "X:1.00 Y:2.00 Z:3.00",
}


class FakePrinter:
    def __init__(self, full=FULL, silent=False):
        self.full = full
        self.silent = silent
        self.received = []
        self.conns = []
        self.server = serve(self._handler, "127.0.0.1", 0, subprotocols=["wsslicer"])
        self.port = self.server.socket.getsockname()[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def _handler(self, ws):
        self.conns.append(ws)
        try:
            for raw in ws:
                self.received.append(raw)
                if self.silent:
                    continue
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(msg, dict) and msg.get("method") == "get" and "ReqPrinterPara" in msg.get("params", {}):
                    ws.send(json.dumps(self.full))
        except Exception:
            pass

    def push(self, obj):
        for ws in list(self.conns):
            ws.send(obj if isinstance(obj, str) else json.dumps(obj))

    def close(self):
        self.server.shutdown()
        self.thread.join(3)


@pytest.fixture
def printer():
    p = FakePrinter()
    yield p
    p.close()


def _plugin(port, **kw):
    return CrealityPlugin({"host": "127.0.0.1", "port": port, "timeout": 2, **kw})


def _vars(*keys, dtype="auto"):
    return [{"id": i, "field": k, "datatype": dtype} for i, k in enumerate(keys)]


def _wait(cond, timeout=3):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_read_full_state(printer):
    p = _plugin(printer.port)
    p.connect()
    try:
        out = p.read(_vars("nozzleTemp", "targetNozzleTemp", "boxTemp", "printProgress", "printLeftTime",
                           "status", "fileName", "err.errcode", "modelFanPct", "gibtsnicht"))
        assert out[0] == pytest.approx(219.85)       # Zahl als Text -> float
        assert out[1] == 220 and out[2] == 35 and out[3] == 42 and out[4] == 1800
        assert out[5] == "printing"
        assert out[6] == "benchy.gcode"
        assert out[7] == 0 and out[8] == 100
        assert 9 not in out                          # unbekannter Schlüssel -> nichts schreiben
        assert p.info()["model"] == "F012"
    finally:
        p.disconnect()


def test_delta_heartbeat_and_error(printer):
    p = _plugin(printer.port)
    p.connect()
    try:
        printer.push({"ModeCode": "heart_beat"})
        assert _wait(lambda: "ok" in printer.received)
        printer.push({"nozzleTemp": 150.5, "err": {"errcode": 2002, "key": 34}})
        assert _wait(lambda: p.read(_vars("nozzleTemp"))[0] == 150.5)
        out = p.read(_vars("status", "err.errcode", "targetNozzleTemp", "bedTemp0"))
        assert out[0] == "error" and out[1] == 2002
        assert out[2] == 220 and out[3] == 59.9      # alte Felder bleiben erhalten
        printer.push({"retGcodeFileInfo2": [{"name": "x"}]})   # einmalige Antworten nicht übernehmen
        time.sleep(0.2)
        assert "retGcodeFileInfo2" not in p.state
    finally:
        p.disconnect()
    # nur Abfragen und "ok" gesendet, nie "set"
    assert all("\"set\"" not in r for r in printer.received)


def test_browse(printer):
    p = _plugin(printer.port)
    p.connect()
    try:
        items = p.browse()
    finally:
        p.disconnect()
    by = {i["params"]["field"]: i for i in items}
    assert by["nozzleTemp"]["unit"] == "°C" and by["nozzleTemp"]["group"] == "Temperaturen"
    assert by["status"]["params"]["datatype"] == "text" and by["status"]["info"] == "printing"
    assert by["printLeftTime"]["unit"] == "s"
    assert "curPosition" not in by and "err" not in by


def test_connection_lost_is_reported(printer):
    p = _plugin(printer.port)
    p.connect()
    try:
        printer.close()
        assert _wait(lambda: p.thread is None or not p.thread.is_alive(), 5)
        with pytest.raises(ConnectionError):
            p.read(_vars("nozzleTemp"))
    finally:
        p.disconnect()


def test_stale_data_is_reported(printer):
    p = _plugin(printer.port, stale_s=15)
    p.connect()
    try:
        p.last_rx -= 20
        with pytest.raises(ConnectionError, match="keine Daten"):
            p.read(_vars("nozzleTemp"))
    finally:
        p.disconnect()


def test_no_data_fails_connect():
    fp = FakePrinter(silent=True)
    try:
        p = CrealityPlugin({"host": "127.0.0.1", "port": fp.port, "timeout": 1})
        with pytest.raises(ConnectionError, match="antwortet nicht"):
            p.connect()
        assert p.thread is None and p.ws is None
    finally:
        fp.close()


def test_unreachable():
    p = CrealityPlugin({"host": "127.0.0.1", "port": 1, "timeout": 1})
    with pytest.raises(ConnectionError, match="nicht erreichbar"):
        p.connect()


def test_derive_status_and_values():
    assert derive_status({}) is None
    assert derive_status({"state": "5"}) == "paused"
    assert derive_status({"state": 0, "err": {"errcode": "0"}}) == "idle"
    assert derive_status({"state": 9}) == "state_9"
    assert value_of({"printFileName": ""}, "fileName") == ""
    with pytest.raises(KeyError):
        value_of({}, "status")


def test_url_and_endpoint():
    assert CrealityPlugin({"host": "192.168.1.5"})._url() == "ws://192.168.1.5:9999/"
    assert CrealityPlugin({"host": "192.168.1.5:9998"})._url() == "ws://192.168.1.5:9998/"
    assert CrealityPlugin({"host": "fe80::1"})._url() == "ws://[fe80::1]:9999/"
    ep = CrealityPlugin({"host": "192.168.1.5", "port": 9999}).endpoint()
    assert ep == {"host": "192.168.1.5", "port": 9999, "transport": "tcp"}
    with pytest.raises(ValueError):
        CrealityPlugin({"host": ""})._url()


def test_hostile_printer_is_bounded(printer, monkeypatch):
    """Ein Gerät, das Unsinn schickt, darf weder den Speicher füllen noch den Empfang beenden."""
    from app.plugins import creality
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")     # Proxy der Umgebung wird nicht benutzt
    monkeypatch.setenv("NO_PROXY", "")
    p = _plugin(printer.port)
    p.connect()
    try:
        for n in range(3):
            printer.push({f"k{n}_{i}": "x" * 3000 for i in range(300)})
        printer.push("[" * 50000 + "]" * 50000)                 # RecursionError im JSON-Parser
        printer.push('{"nozzleTemp": NaN, "bedTemp0": Infinity, "boxTemp": 1e999}')
        printer.push({"K" * 500: 1, "big": {"a": "y" * 20000}, "printFileName": "/a/" + "f" * 9000})
        printer.push({"printProgress": 77})
        assert _wait(lambda: p.read(_vars("printProgress")).get(0) == 77)
        assert p.thread.is_alive()
        assert len(p.state) <= creality.MAX_KEYS
        assert all(len(k) <= creality.MAX_KEY_LEN for k in p.state)
        assert all(len(v) <= creality.MAX_TEXT for v in p.state.values() if isinstance(v, str))
        assert "big" not in p.state
        out = p.read(_vars("nozzleTemp", "bedTemp0", "boxTemp", "targetNozzleTemp"))
        assert 0 not in out and 1 not in out and 2 not in out   # NaN/inf -> kein Wert
        assert out[3] == 220
    finally:
        p.disconnect()


@pytest.mark.parametrize("host", ["user@10.0.0.1", "10.0.0.1?x=1", "10.0.0.1 x", "a#b"])
def test_host_is_validated(host):
    with pytest.raises(ValueError):
        CrealityPlugin({"host": host})._url()


@pytest.mark.parametrize("host,url", [("192.168.178.30", "ws://192.168.178.30:9999/"),
                                      ("ws://k2pro.lan:9999/x", "ws://k2pro.lan:9999/"),
                                      ("fe80::1", "ws://[fe80::1]:9999/"), ("10.0.0.1:8000", "ws://10.0.0.1:8000/")])
def test_host_forms(host, url):
    assert CrealityPlugin({"host": host})._url() == url
