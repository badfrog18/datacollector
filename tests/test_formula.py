"""Tests für Formel-Variablen: Parser ohne eval und Plugin 'formula'.

Ausführen:  python -m pytest tests
"""
import math
import os
import sys
import tempfile
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("COLLECTOR_DB", os.path.join(tempfile.mkdtemp(), "collector.db"))

from app import formula as fx  # noqa: E402

V = {"PV": 5000.0, "Einspeisung": 1200.0, "Bezug": 0.0, "Leistung L1": 230.0, "Fronius/PAC": 4800.0}


def calc(text, values=V):
    def lookup(n):
        if n not in values:
            raise fx.MissingValue(n)
        return values[n]
    return fx.evaluate(fx.compile_formula(text), lookup)


@pytest.mark.parametrize("text,exp", [
    ("PV - Einspeisung", 3800), ("1 + 2 * 3", 7), ("(1 + 2) * 3", 9), ("2^3^2", 512), ("-2^2", -4),
    ("10 % 4", 2), ("1e3 / 4", 250), (".5 + 1.", 1.5), ("max(0, Einspeisung - PV)", 0),
    ("min(3, 1, 2)", 1), ("avg(1, 2, 3, 6)", 3), ("abs(-4)", 4), ("round(2.345, 2)", 2.35), ("round(2.5)", 2),
    ("sqrt(16)", 4), ("floor(-1.5)", -2), ("ceil(1.2)", 2), ("[Leistung L1] * 3", 690),
    ("[Fronius/PAC] / 1000", 4.8), ("PV > 100", 1), ("PV <= 100", 0), ("PV == 5000", 1), ("PV != 5000", 0),
    ("if(Bezug != 0, PV / Bezug, -1)", -1), ("default(PV / Bezug, 0)", 0), ("default(Fehlt, 7)", 7),
    ("MAX(1, 2)", 2), ("  PV  ", 5000),
])
def test_rechnen(text, exp):
    assert calc(text) == pytest.approx(exp)


@pytest.mark.parametrize("text", [
    "", "1 +", "(1", "1)", "foo(1)", "__import__('os')", "a; b", "abs()", "abs(1, 2)",
    "if(1, 2)", "[]", "1 2", "PV = 3", "'text'", "x" * 1001, "(" * 50 + "1" + ")" * 50, "-" * 60 + "1",
])
def test_syntaxfehler(text):
    with pytest.raises(fx.FormulaError):
        fx.compile_formula(text)


def test_keine_python_auswertung():
    # Punkte gehören zum Variablennamen, Attribute/Aufrufe gibt es nicht
    tree = fx.compile_formula("PV.__class__")
    assert tree == ("ref", "PV.__class__")
    with pytest.raises(fx.MissingValue):
        calc("PV.__class__")


def test_laufzeitfehler():
    with pytest.raises(ZeroDivisionError):
        calc("PV / Bezug")
    with pytest.raises(ZeroDivisionError):
        calc("PV % Bezug")
    with pytest.raises(fx.MissingValue):
        calc("PV - Fehlt")
    with pytest.raises(OverflowError):
        calc("10 ^ 400")
    with pytest.raises(ValueError):
        calc("sqrt(-1)")
    # if wertet nur den gewählten Zweig aus
    assert calc("if(0, Fehlt, 1)") == 1


def test_references():
    assert fx.references(fx.compile_formula("max(0, PV - [Fronius/PAC]) + PV")) == ["PV", "Fronius/PAC"]


# ---------- Plugin mit echtem Store und Manager ----------
class _W:
    def __init__(self, values):
        self.values = values


@pytest.fixture()
def env(monkeypatch):
    from app import store
    from app.collector import manager
    from app.plugins.formula import FormulaPlugin
    tag = str(time.time_ns())
    c1 = store.create_connection({"name": "Fronius" + tag, "type": "simulator", "params": {}})
    c2 = store.create_connection({"name": "Zaehler" + tag, "type": "simulator", "params": {}})
    pv = store.create_variable(c1, {"name": "PAC" + tag, "params": {}})
    ein = store.create_variable(c2, {"name": "Einspeisung" + tag, "params": {}})
    dup1 = store.create_variable(c1, {"name": "Dup" + tag, "params": {}})
    dup2 = store.create_variable(c2, {"name": "Dup" + tag, "params": {}})
    txt = store.create_variable(c2, {"name": "Text" + tag, "params": {}})
    now = time.time()
    monkeypatch.setattr(manager, "workers", {
        c1: _W({pv: {"value": 5000.0, "ts": now}, dup1: {"value": 1, "ts": now}}),
        c2: _W({ein: {"value": 1200, "ts": now}, dup2: {"value": 2, "ts": now},
                txt: {"value": "aus", "ts": now}}),
    })
    p = FormulaPlugin({"max_age_s": 120})
    p.connect()
    yield p, tag, manager, (c1, c2, pv, ein)
    for c in (c1, c2):
        store.delete_connection(c)


def test_plugin(env):
    p, t, manager, (c1, c2, pv, ein) = env
    F = 9_000_000   # Formel-IDs fern der Variablen-IDs, sonst Kollision in frischer Test-DB (id 1 = PAC)
    res = p.read([
        {"id": F + 1, "formula": f"max(0, PAC{t} - Einspeisung{t})"},
        {"id": F + 2, "formula": f"[Fronius{t}/Dup{t}] + [Zaehler{t}/Dup{t}]"},
        {"id": F + 3, "formula": f"Dup{t}"},
        {"id": F + 4, "formula": "Gibtsnicht"},
        {"id": F + 5, "formula": f"PAC{t} / 0"},
        {"id": F + 6, "formula": f"Text{t} + 1"},
        {"id": F + 7, "formula": "1 +"},
        {"id": F + 8, "formula": "[1] * 2"},     # baut auf Ergebnis von id 1 im selben Zyklus auf
    ])
    assert res[F + 1] == 3800
    assert res[F + 2] == 3
    assert "mehreren Verbindungen" in str(res[F + 3])
    assert "Unbekannte Variable" in str(res[F + 4])
    assert str(res[F + 5]) == "Division durch 0"
    assert "keine Zahl" in str(res[F + 6])
    assert str(res[F + 7]).startswith("Formel:")
    assert isinstance(res[F + 8], ValueError)   # "1" ist kein Variablenname


def test_plugin_reihenfolge_und_zirkel(env):
    from app import store
    p, t, manager, (c1, c2, pv, ein) = env
    a = store.create_variable(c2, {"name": "A" + t, "params": {}})
    b = store.create_variable(c2, {"name": "B" + t, "params": {}})
    x = store.create_variable(c2, {"name": "X" + t, "params": {}})
    y = store.create_variable(c2, {"name": "Y" + t, "params": {}})
    res = p.read([{"id": a, "formula": f"B{t} * 2"}, {"id": b, "formula": f"PAC{t} / 1000"},
                  {"id": x, "formula": f"Y{t} + 1"}, {"id": y, "formula": f"X{t} + 1"}])
    assert res[a] == 10 and res[b] == 5          # A nutzt B, obwohl B danach kommt
    assert "Zirkelbezug" in str(res[x]) or "Zirkelbezug" in str(res[y])


def test_plugin_veraltet(env):
    p, t, manager, (c1, c2, pv, ein) = env
    manager.workers[c2].values[ein]["ts"] = time.time() - 500
    res = p.read([{"id": 1, "formula": f"PAC{t} - Einspeisung{t}"},
                  {"id": 2, "formula": f"PAC{t} - default(Einspeisung{t}, 0)"}])
    assert "veraltet" in str(res[1])
    assert res[2] == 5000
    p.params["max_age_s"] = 0
    assert p.read([{"id": 1, "formula": f"PAC{t} - Einspeisung{t}"}])[1] == 3800


def test_validierung():
    from app.plugins.formula import FormulaPlugin
    FormulaPlugin.validate_variable({"formula": "a + b"})
    with pytest.raises(ValueError):
        FormulaPlugin.validate_variable({"formula": "a +"})
    assert math.isfinite(calc("PV"))
