"""EtherNet/IP-Plugin: Omron- und Generisch-Modus gegen eine Nachbildung, Logix-Teile mit Attrappe."""
import socket
import struct
import threading

import pytest

pytest.importorskip("pycomm3")

from app.plugins.enip import (GENERIC, LOGIX, OMRON, EnipPlugin, decode, decode_typed,  # noqa: E402
                              parse_attr, symbolic_path)

OMRON_TAGS = {  # Name -> (Typcode, Daten)
    "Temp": (0xCA, struct.pack("<f", 21.5)),
    "Zaehler": (0xC8, struct.pack("<I", 123456)),
    "Ein": (0xC1, b"\x01\x00"),
    "Name": (0xD0, struct.pack("<H", 5) + b"Halle"),
    "Arr[2]": (0xC3, struct.pack("<h", -7)),
    "Global.Feld": (0xCB, struct.pack("<d", 1.25)),
}
IDENTITY = {1: struct.pack("<H", 47), 2: struct.pack("<H", 12), 3: struct.pack("<H", 1234),
            5: struct.pack("<H", 0x0060), 6: struct.pack("<I", 0xC0FFEE), 7: bytes([7]) + b"NX102-9"}


def parse_epath(b):
    """Symbolischer bzw. logischer Pfad -> ('sym', 'Name[2].x') oder ('log', (klasse, instanz, attribut))."""
    parts, log, i = [], [], 0
    while i < len(b):
        t = b[i]
        if t == 0x91:
            n = b[i + 1]
            parts.append(b[i + 2:i + 2 + n].decode())
            i += 2 + n + (n % 2)
        elif t == 0x28:
            parts[-1] += f"[{b[i + 1]}]"
            i += 2
        elif t in (0x20, 0x24, 0x30):
            log.append(b[i + 1])
            i += 2
        elif t in (0x21, 0x25, 0x31):
            log.append(struct.unpack_from("<H", b, i + 2)[0])
            i += 4
        else:
            raise ValueError(hex(t))
    return ("sym", ".".join(parts)) if parts else ("log", tuple(log))


def cip_reply(service, status=0, data=b""):
    return bytes([service | 0x80, 0, status, 0]) + data


class FakeEnip:
    """Sehr kleine EtherNet/IP-Nachbildung: RegisterSession, Forward Open/Close, Read Tag 0x4C, Get_Attribute_Single."""

    def __init__(self):
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(5)
        self.port = self.srv.getsockname()[1]
        self.reads = 0
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def cip(self, msg):
        svc, words = msg[0], msg[1]
        path, data = msg[2:2 + words * 2], msg[2 + words * 2:]
        if svc in (0x54, 0x5B):         # (Large) Forward Open
            return cip_reply(svc, 0, struct.pack("<IIHHIIIBB", 0x1111, 0x2222, 1, 1, 1, 1000, 1000, 0, 0))
        if svc == 0x4E:
            return cip_reply(svc, 0, b"\x00" * 10)
        kind, ref = parse_epath(path)
        if svc == 0x4C and kind == "sym":
            self.reads += 1
            if ref not in OMRON_TAGS:
                return cip_reply(svc, 0x05)       # Path destination unknown
            code, raw = OMRON_TAGS[ref]
            return cip_reply(svc, 0, bytes([code, 0]) + raw)
        if svc == 0x0E and kind == "log" and ref[:2] == (1, 1):
            if len(data):
                return cip_reply(svc, 0x15)       # Too much data
            if ref[2] in IDENTITY:
                return cip_reply(svc, 0, IDENTITY[ref[2]])
            return cip_reply(svc, 0x14)           # Attribute not supported
        return cip_reply(svc, 0x08)               # Service not supported

    def _serve(self, c):
        try:
            while True:
                hdr = c.recv(24, socket.MSG_WAITALL)
                if len(hdr) < 24:
                    return
                cmd, ln, sess, _st, ctx, opt = struct.unpack("<HHII8sI", hdr)
                body = c.recv(ln, socket.MSG_WAITALL) if ln else b""
                if cmd == 0x65:
                    out, sess = body, 0x42
                elif cmd == 0x66:
                    return
                elif cmd == 0x6F:   # SendRRData: Null-Adresse + Unconnected Data
                    msg = body[16:]
                    rep = self.cip(msg)
                    out = struct.pack("<IHHHHHH", 0, 0, 2, 0, 0, 0xB2, len(rep)) + rep
                elif cmd == 0x70:   # SendUnitData: Connected Address + Connected Data (Sequenz + CIP)
                    seq = body[20:22]
                    rep = seq + self.cip(body[22:])
                    out = struct.pack("<IHHHHIHH", 0, 0, 2, 0xA1, 4, 0x1111, 0xB1, len(rep)) + rep
                else:
                    out = b""
                c.sendall(struct.pack("<HHII8sI", cmd, len(out), sess, 0, ctx, opt) + out)
        except OSError:
            pass
        finally:
            c.close()

    def close(self):
        self.srv.close()


@pytest.fixture
def fake():
    f = FakeEnip()
    yield f
    f.close()


def _vars(*specs):
    return [{"id": i + 1, "name": f"v{i}", **s} for i, s in enumerate(specs)]


def test_helpers():
    assert parse_attr("@1/1/7") == (1, 1, 7)
    assert parse_attr("@0x01 / 1 / 0x07") == (1, 1, 7)
    assert parse_attr("Motor.Speed") is None
    assert symbolic_path("Temp") == bytes([3, 0x91, 4]) + b"Temp"
    assert symbolic_path("Arr[2]") == bytes([4, 0x91, 3]) + b"Arr\x00" + bytes([0x28, 2])
    assert decode(struct.pack("<f", 1.5), "REAL") == 1.5
    assert decode(b"\x05\x00Hallo", "STRING") == "Hallo"
    assert decode(b"\x01\x02", "") == 0x0201
    assert decode_typed(bytes([0xC4, 0]) + struct.pack("<i", -5)) == -5
    assert decode_typed(bytes([0xA0, 2, 0x12, 0x34]) + b"\x00" * 4, "UDINT") == 0
    with pytest.raises(ValueError):
        decode_typed(bytes([0xA0, 2, 0x12, 0x34]))
    with pytest.raises(ValueError):
        decode(b"\x01", "DINT")


def test_validate():
    for ok in ("Motor.Speed", "Program:Main.Zaehler", "Werte[3]", "Status.5", "Arr[1,2].x", "@1/1/7"):
        EnipPlugin.validate_variable({"tag": ok})
    for bad in ("", "1abc", "a b", "@1/1", "x;y"):
        with pytest.raises(ValueError):
            EnipPlugin.validate_variable({"tag": bad})


def test_omron(fake):
    p = EnipPlugin({"host": "127.0.0.1", "port": fake.port, "family": OMRON, "timeout": 2})
    p.connect()
    try:
        r = p.read(_vars({"tag": "Temp"}, {"tag": "Zaehler"}, {"tag": "Ein"}, {"tag": "Name"},
                         {"tag": "Arr[2]"}, {"tag": "Global.Feld"}, {"tag": "Fehlt"}, {"tag": "@1/1/7"},
                         {"tag": "Zaehler", "datatype": "UINT"}))
        assert r[1] == pytest.approx(21.5)
        assert r[2] == 123456
        assert r[3] is True
        assert r[4] == "Halle"
        assert r[5] == -7
        assert r[6] == 1.25
        assert isinstance(r[7], KeyError) and "Netzwerkvariable" in str(r[7])
        assert r[8] == int.from_bytes(IDENTITY[7], "little")   # auto: Zahl bis 8 Byte
        assert r[9] == 123456 & 0xFFFF
        items = p.browse()
        assert {i["params"]["tag"] for i in items} >= {"@1/1/7", "@1/1/1"}
    finally:
        p.disconnect()


def test_generic(fake):
    p = EnipPlugin({"host": "127.0.0.1", "port": fake.port, "family": GENERIC, "timeout": 2})
    p.connect()
    try:
        r = p.read(_vars({"tag": "@1/1/7", "datatype": "SHORT_STRING"}, {"tag": "@1/1/6", "datatype": "UDINT"},
                         {"tag": "@1/1/99"}, {"tag": "Temp"}))
        assert r[1] == "NX102-9"
        assert r[2] == 0xC0FFEE
        assert isinstance(r[3], KeyError)
        assert isinstance(r[4], ValueError)
    finally:
        p.disconnect()


def test_unreachable():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    p = EnipPlugin({"host": "127.0.0.1", "port": port, "family": OMRON, "timeout": 1})
    with pytest.raises(ConnectionError):
        p.connect()


class FakeLogix:
    tags = {
        "Speed": {"tag_type": "atomic", "data_type": "REAL", "dimensions": [0, 0, 0], "external_access": "Read/Write"},
        "Werte": {"tag_type": "atomic", "data_type": "DINT", "dimensions": [3, 0, 0], "external_access": "Read/Write"},
        "Gross": {"tag_type": "atomic", "data_type": "INT", "dimensions": [500, 0, 0], "external_access": "Read/Write"},
        "Geheim": {"tag_type": "atomic", "data_type": "INT", "dimensions": [0, 0, 0], "external_access": "None"},
        "Program:Main.Motor": {"tag_type": "struct", "dimensions": [0, 0, 0], "external_access": "Read/Write",
                               "data_type": {"name": "MOTOR", "attributes": ["ZZZZZZZZZZMOTOR0", "Ein", "Ist", "Name", "Hist"],
                                             "internal_tags": {
                                                 "ZZZZZZZZZZMOTOR0": {"tag_type": "atomic", "data_type": "SINT"},
                                                 "Ein": {"tag_type": "atomic", "data_type": "BOOL"},
                                                 "Ist": {"tag_type": "atomic", "data_type": "REAL"},
                                                 "Name": {"tag_type": "struct", "data_type": {"name": "STRING", "string": 82}},
                                                 "Hist": {"tag_type": "atomic", "data_type": "REAL", "array": 10}}}},
    }

    def read(self, *tags):
        from pycomm3 import Tag
        vals = {"Speed": 12.5, "Program:Main.Motor": {"Ein": True, "Ist": 3.0}}
        return [Tag(t, vals.get(t), None, None if t in vals else "Tag doesn't exist - Path destination unknown")
                for t in tags]


def test_logix_browse_and_read():
    p = EnipPlugin({"host": "127.0.0.1", "family": LOGIX})
    p.plc = FakeLogix()
    names = [i["params"]["tag"] for i in p.browse()]
    assert names == ["Gross", "Program:Main.Motor.Ein", "Program:Main.Motor.Ist", "Program:Main.Motor.Name",
                     "Program:Main.Motor.Hist", "Speed", "Werte[0]", "Werte[1]", "Werte[2]"]
    r = p.read(_vars({"tag": "Speed"}, {"tag": "Program:Main.Motor"}, {"tag": "Fehlt"}))
    assert r[1] == 12.5
    assert r[2] == {"Ein": True, "Ist": 3.0}
    assert isinstance(r[3], KeyError)
