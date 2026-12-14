"""Plausibilitätsprüfung aller Modbus-Gerätevorlagen und Dekodierung typischer Rohwerte.

Ausführen:  python -m pytest tests   (oder einfach: python tests/test_modbus_templates.py)
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.plugins import _modbus_templates as tpl  # noqa: E402
from app.plugins.modbus_tcp import ORDERS, REG_TYPES, TYPES, _decode  # noqa: E402


def test_templates_plausible():
    for name, rows in tpl.TEMPLATES.items():
        names = [r[0] for r in rows]
        assert len(names) == len(set(names)), f"{name}: doppelte Variablennamen"
        for row in rows:
            n, label, rtype, addr, dtype, scale, sf, invalid, unit = row[:9]
            extra = row[9] if len(row) > 9 else {}
            assert n.isidentifier() and label, (name, n)
            assert rtype in REG_TYPES, (name, n, rtype)
            assert dtype in TYPES, (name, n, dtype)
            assert 0 <= addr <= 0xFFFF, (name, n, addr)
            assert scale and scale > 0, (name, n)
            assert unit is None or 0 <= unit <= 255, (name, n, unit)
            assert extra.get("byte_order", ORDERS[0]) in ORDERS, (name, n)
        for base in ("0-basiert", "1-basiert"):
            items = tpl.browse_items(name, base)
            assert len(items) == len(rows)


def _words(fmt, value):
    raw = struct.pack(">" + fmt, value)
    return [int.from_bytes(raw[i:i + 2], "big") for i in range(0, len(raw), 2)]


def test_word_swap_templates_decode():
    """Kostal/iDM (FLOAT32) und Sungrow (UINT32) liefern das niederwertige Wort zuerst."""
    order = "CDAB (Word Swap)"
    regs = _words("f", 230.5)[::-1]
    assert abs(_decode(regs, "FLOAT32", order) - 230.5) < 1e-6
    regs = _words("I", 123456)[::-1]
    assert _decode(regs, "UINT32", order) == 123456
    kostal = {r[0]: r for r in tpl.KOSTAL}
    assert kostal["ac_leistung"][9]["byte_order"] == order
    assert {r[0]: r for r in tpl.SUNGROW}["pv_ertrag_gesamt"][9]["byte_order"] == order


def test_one_based_docs_converted():
    """Sungrow und Stiebel zählen in der Doku ab 1; die Vorlage enthält Protokoll-Adressen."""
    assert {r[0]: r[3] for r in tpl.SUNGROW}["dc_leistung"] == 5016          # Doku 5017
    assert {r[0]: r[3] for r in tpl.STIEBEL}["aussentemperatur"] == 506      # Doku 507
    item = {i["name"]: i for i in tpl.browse_items("Sungrow SH Hybrid-Wechselrichter (Unit-ID 1)", "1-basiert")}
    assert item["dc_leistung"]["params"]["address"] == 5017


if __name__ == "__main__":
    test_templates_plausible()
    test_word_swap_templates_decode()
    test_one_based_docs_converted()
    print("ok")
