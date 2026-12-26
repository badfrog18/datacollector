"""Siemens SENTRON PAC: Registeradressen der Vorlagen und Lesen an einer Nachbildung.

Die Nachbildung antwortet wie im Handbuch beschrieben: Nicht belegte Offsets und Zugriffe mitten in einen
Wert ergeben „Illegal data address“ (Ausnahmecode 2).
"""
import os
import socketserver
import struct
import sys
import threading

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import units  # noqa: E402
from app.plugins import _modbus_templates as tpl  # noqa: E402
from app.plugins.modbus_tcp import TYPES, ModbusTcpPlugin  # noqa: E402

PAC = [n for n in tpl.TEMPLATES if "SENTRON" in n]


class FakePac(socketserver.ThreadingTCPServer):
    """Kleiner Modbus-TCP-Server; values = {Adresse: (Datentyp, Rohwert)}."""
    allow_reuse_address = daemon_threads = True

    def __init__(self, values, max_values=None):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.regs, self.starts, self.ends, self.requests = {}, set(), set(), []
        self.max_values = max_values
        for addr, (dtype, val) in values.items():
            n, fmt = TYPES[dtype]
            raw = struct.pack(">" + fmt, val)
            self.regs.update({addr + i: raw[2 * i:2 * i + 2] for i in range(n)})
            self.starts.add(addr)
            self.ends.add(addr + n)

    def answer(self, fc, start, count):
        self.requests.append((start, count))
        block = range(start, start + count)
        inside = sum(1 for a in self.starts if a in block)
        if (start not in self.starts or start + count not in self.ends or any(a not in self.regs for a in block)
                or (self.max_values and inside > self.max_values)):
            return bytes([fc | 0x80, 2])
        return bytes([fc, count * 2]) + b"".join(self.regs[a] for a in block)


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        while len(head := self.rfile.read(7)) == 7:
            tid, _, length, unit = struct.unpack(">HHHB", head)
            fc, start, count = struct.unpack(">BHH", self.rfile.read(length - 1))
            pdu = self.server.answer(fc, start, count)
            self.wfile.write(struct.pack(">HHHB", tid, 0, len(pdu) + 1, unit) + pdu)


@pytest.fixture()
def run():
    """Startet Nachbildung + Plugin und räumt beides wieder auf."""
    opened = []

    def _run(values, template, max_values=None, base="0-basiert"):
        srv = FakePac(values, max_values)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        p = ModbusTcpPlugin({"host": "127.0.0.1", "port": srv.server_address[1], "template": template,
                             "address_base": base, "timeout": 2})
        p.connect()
        opened.append((srv, p))
        variables = [{"id": i["name"], **i["params"]} for i in p.browse()]
        return srv, p, variables, {i["name"]: i["scale"] for i in p.browse()}

    yield _run
    for srv, p in opened:
        p.disconnect()
        srv.shutdown()
        srv.server_close()


def _device(template):
    """Zu jeder Adresse der Vorlage einen eindeutigen Wert; belegt sind genau die Register der Vorlage."""
    return {r[3]: (r[4], r[3] if "INT" in r[4] else r[3] + 0.5) for r in tpl.TEMPLATES[template]}


@pytest.mark.parametrize("name,expected", [
    ("Siemens SENTRON PAC2200 / PAC2200CLP", {"spannung_l1": 1, "frequenz": 55, "leistung": 65, "strom_n": 71,
                                             "bezug_t1": 801, "abgabe_t1": 809, "bezug_t1_l3": 921}),
    ("Siemens SENTRON PAC3200 / PAC3200T", {"leistung_l1": 25, "leistung": 65, "thd_spannung_l1": 43,
                                           "unsymmetrie_strom": 73, "bezug_t1": 801, "schein_t2": 837}),
    ("Siemens SENTRON PAC3120 / PAC3220", {"leistung": 65, "thd_strom_l3": 53, "strom_n": 223, "abgabe_t2_l3": 933}),
    ("Siemens SENTRON PAC4200", {"leistung": 65, "thd_spannung_l1": 261, "thd_strom_l1": 267, "strom_n": 295,
                                "bezug_t1": 801}),
    # Handbuch zählt hier ab 1 (Register 201, 233, 801, 813)
    ("Siemens SENTRON PAC5100 / PAC5200", {"spannung_l1": 200, "leistung": 232, "energie_je_impuls": 800,
                                          "impulse_bezug": 812}),
    ("Siemens SENTRON PAC3100 (RS485)", {"strom_n": 37, "frequenz": 39, "leistung": 49, "energie": 801}),
    ("Siemens SENTRON PAC4220", {"leistung": 65, "blindleistung": 297, "bezug_t1": 801, "bezug_t1_l1": 841}),
    # 7KT PAC1600: Handbuch-Adresse − 1
    ("Siemens SENTRON PAC1600 7KT1651/7KT1652 (RS485)", {"spannung_l1": 1, "energie": 0x1A1F}),
    ("Siemens SENTRON PAC1600 7KT1661/7KT1662 (RS485)", {"leistung": 0x39, "bezug": 0x1B1F, "abgabe": 0x1B23}),
    ("Siemens SENTRON PAC1600 7KT1665/7KT1666 (RS485)", {"frequenz": 0x31, "bezug": 0x1A1F, "bezug_l1": 0x1A33,
                                                        "abgabe_l3": 0x1A5D}),
    ("Siemens SENTRON PAC1020 (RS485)", {"leistung_l1": 19, "blindleistung_l1": 25, "leistung": 41, "energie": 801}),
])
def test_addresses(name, expected):
    addr = {r[0]: r[3] for r in tpl.TEMPLATES[name]}
    assert {k: addr[k] for k in expected} == expected


@pytest.mark.parametrize("name", PAC)
def test_no_overlap_and_units(name):
    rows = sorted(tpl.TEMPLATES[name], key=lambda r: r[3])
    for a, b in zip(rows, rows[1:]):
        assert a[3] + TYPES[a[4]][0] <= b[3], (name, a[0], b[0])
    unit = {i["name"]: i.get("unit") for i in units.fill(tpl.browse_items(name, "0-basiert"))}
    assert unit["leistung"] == "W" and unit["spannung_l1"] == "V" and unit["strom_l1"] == "A"
    assert unit.get("bezug_t1", "kWh") == "kWh"


@pytest.mark.parametrize("name", PAC)
@pytest.mark.parametrize("base", ["0-basiert", "1-basiert"])
def test_read_all(run, name, base):
    values = _device(name)
    srv, p, variables, _ = run(values, name, base=base)
    want = {r[0]: values[r[3]][1] for r in tpl.TEMPLATES[name]}
    assert p.read(variables) == pytest.approx(want)
    # Ab dem zweiten Zyklus: keine abgelehnten Blöcke mehr und deutlich weniger Anfragen als Werte
    srv.requests.clear()
    assert p.read(variables) == pytest.approx(want)
    if "7KT1651" not in name:   # dort liegt zwischen allen Werten eine Lücke
        assert len(srv.requests) <= len(variables) / (1.4 if "PAC1600" in name else 3)
    assert max(c for _, c in srv.requests) <= tpl.MAX_REGS.get(name, 120)
    assert all(srv.answer(3, s, c)[0] == 3 for s, c in list(srv.requests))


def test_energy_kwh(run):
    name = "Siemens SENTRON PAC2200 / PAC2200CLP"
    values = {**_device(name), 801: ("FLOAT64", 123456789.0)}   # Wh im Gerät
    _, p, variables, scale = run(values, name)
    assert p.read(variables)["bezug_t1"] * scale["bezug_t1"] == pytest.approx(123456.789)


def test_not_available_values_skipped(run):
    """PAC5100/5200 melden Überlauf als +Inf und ungültige Werte als NaN: nichts schreiben."""
    name = "Siemens SENTRON PAC5100 / PAC5200"
    values = {**_device(name), 274: ("FLOAT32", float("nan")), 200: ("FLOAT32", float("inf"))}
    _, p, variables, _ = run(values, name)
    got = p.read(variables)
    assert "frequenz" not in got and "spannung_l1" not in got and got["spannung_l2"] == pytest.approx(202.5)


def test_single_value_devices_still_work(run):
    """Geräte mit höchstens einem Wert je Anfrage (z. B. KEBA) lesen weiterhin einzeln."""
    name = "KEBA P30 x-Serie / P40 Wallbox (Unit-ID 255)"
    values = _device(name)
    srv, p, variables, _ = run(values, name, max_values=1)
    want = {r[0]: values[r[3]][1] for r in tpl.TEMPLATES[name]}
    assert p.read(variables) == want
    srv.requests.clear()
    assert p.read(variables) == want
    assert len(srv.requests) == len(variables)


def test_one_missing_register_keeps_others(run):
    """Fehlt ein Register (andere Variante/Firmware), liefert nur diese Variable einen Fehler."""
    name = "Siemens SENTRON PAC3200 / PAC3200T"
    values = _device(name)
    del values[213]
    _, p, variables, _ = run(values, name)
    for _ in range(2):
        got = p.read(variables)
        assert isinstance(got["betriebsstunden"], Exception)
        assert sum(isinstance(v, Exception) for v in got.values()) == 1


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
