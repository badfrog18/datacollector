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
    "if(1, 2)", "[]", "1 2", "PV = 3", "'text", "x" * 1001, "(" * 50 + "1" + ")" * 50, "-" * 60 + "1",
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


# ---------- Zeitfunktionen ----------
def tcalc(text, values, ctx):
    def lookup(n):
        if n not in values:
            raise fx.MissingValue(n)
        return values[n]
    return fx.evaluate(fx.compile_formula(text), lookup, ctx)


def run(text, samples, gap=300, states=None):
    """samples: [(t, wert | None)] -> Ergebnisse (Exception statt Wert, wenn keiner)."""
    states = {} if states is None else states
    out = []
    for t, v in samples:
        ctx = fx.TimeContext(states, t, gap)
        try:
            out.append(tcalc(text, {} if v is None else {"P": v}, ctx))
        except (fx.MissingValue, ArithmeticError, ValueError) as e:
            out.append(e)
    return out, states


@pytest.mark.parametrize("text", [
    "mean(P)", "mean(P, X)", "mean(P, 0)", "mean(P, 1e9)", "delta(P, -5)", "integral(P, 3)", "integral()",
])
def test_zeit_syntax(text):
    with pytest.raises(fx.FormulaError):
        fx.compile_formula(text)


def test_zeit_ohne_kontext():
    with pytest.raises(fx.FormulaError):
        calc("integral(PV)")


def test_integral_w_zu_kwh():
    # 1000 W eine Stunde lang alle 10 s -> 1 kWh
    res, st = run("integral(P) / 1000", [(i * 10, 1000.0) for i in range(361)])
    assert res[0] == 0 and res[-1] == pytest.approx(1.0)
    # Trapez: Rampe 0 -> 3600 W in einer Stunde = 1,8 kWh
    res, _ = run("integral(P)", [(i * 60, i * 60.0) for i in range(61)])
    assert res[-1] == pytest.approx(1800)


def test_integral_luecke_und_fehlender_wert():
    s = [(0, 1000.0), (3600, 1000.0)]                 # 1 h Lücke > 300 s: nicht überbrückt
    res, st = run("integral(P)", s)
    assert res[-1] == 0
    # fehlender Wert: Summe bleibt stehen, kurze Lücke (120 s) wird überbrückt
    res, st = run("integral(P)", [(0, 3600.0), (60, None), (120, 3600.0)])
    assert res == [0, 0, pytest.approx(120)]
    # ganz ohne Wert und ohne Summe: kein Ergebnis
    res, _ = run("integral(P)", [(0, None)])
    assert isinstance(res[0], fx.MissingValue)
    # gap 0 = unbegrenzt
    res, _ = run("integral(P)", s, gap=0)
    assert res[-1] == pytest.approx(1000)


def test_integral_neustart_und_formelaenderung():
    import json
    _, st = run("integral(P)", [(0, 3600.0), (100, 3600.0)])
    saved = json.loads(json.dumps(st))               # wie in der DB
    tree = fx.compile_formula("integral(P) / 1000")    # Rest der Formel geändert: Summe bleibt
    states = fx.clean_states(saved, fx.time_keys(tree))
    res, _ = run("integral(P) / 1000", [(160, 3600.0)], states=states)
    assert res[0] == pytest.approx(0.16)
    tree = fx.compile_formula("integral(P * 2)")       # Argument geändert: beginnt neu
    assert fx.clean_states(saved, fx.time_keys(tree)) == {}
    # beschädigter Zustand -> leer statt Absturz
    bad = {k: {"sum": "x", "t": None, "b": [[1, "a", 2]]} for k in saved}
    assert fx.clean_states(bad) == {k: {"b": []} for k in saved}
    assert fx.clean_states("kaputt") == {}


def test_delta():
    res, _ = run("delta(P)", [(0, 10.0), (10, 12.5), (20, 12.0), (1000, 20.0), (1010, 21.0)])
    assert isinstance(res[0], fx.MissingValue)
    assert res[1:3] == [2.5, -0.5]
    assert isinstance(res[3], fx.MissingValue)      # Lücke > 300 s
    assert res[4] == 1
    # Zählerstand: Verbrauch der letzten Stunde, Werte alle 60 s
    samples = [(i * 60, 100 + i * 0.05) for i in range(121)]
    res, st = run("delta(P, 3600)", samples)
    assert all(isinstance(r, fx.MissingValue) for r in res[:59])
    assert res[60] == pytest.approx(3.0) and res[-1] == pytest.approx(3.0)
    assert len(next(iter(st.values()))["p"]) <= fx.BUCKETS + 2
    # Lücke am Fensteranfang
    res, _ = run("delta(P, 600)", [(0, 1.0), (60, 2.0), (2000, 3.0), (2060, 4.0)])
    assert isinstance(res[2], fx.MissingValue) and isinstance(res[3], fx.MissingValue)


def test_mean():
    # 0 W für 5 min, dann 1000 W für 5 min -> Mittel über 10 min ~ 500 W (Trapez am Sprung)
    samples = [(i * 10, 0.0 if i * 10 < 300 else 1000.0) for i in range(61)]
    res, st = run("mean(P, 600)", samples)
    assert res[0] == 0
    assert res[-1] == pytest.approx(500, abs=10)
    # nach weiteren 10 min mit 1000 W nur noch 1000
    res, _ = run("mean(P, 600)", [(600 + i * 10, 1000.0) for i in range(1, 61)], states=st)
    assert res[-1] == pytest.approx(1000)
    # fehlende Werte: Mittel aus dem, was im Fenster liegt; ganz leer -> kein Wert
    res, _ = run("mean(P, 60)", [(0, 10.0), (10, 10.0), (20, None), (5000, None)])
    assert res[2] == 10 and isinstance(res[3], fx.MissingValue)
    # Speicher begrenzt
    _, st = run("mean(P, 60)", [(i * 0.1, 1.0) for i in range(3000)])
    assert len(next(iter(st.values()))["b"]) <= fx.BUCKETS + 1


def test_zeit_uhr_zurueck():
    res, _ = run("integral(P)", [(1000, 3600.0), (500, 3600.0), (560, 3600.0)])
    assert res == [0, 0, pytest.approx(60)]
    res, _ = run("mean(P, 60)", [(1000, 5.0), (500, 7.0), (510, 7.0)])
    assert res[-1] == 7


def test_plugin_integral_ueberlebt_neustart(env):
    from app import store
    from app.plugins.formula import FormulaPlugin
    p, t, manager, (c1, c2, pv, ein) = env
    vid = store.create_variable(c2, {"name": "E" + t, "params": {}})
    var = {"id": vid, "formula": f"integral(PAC{t}) / 1000"}
    assert p.read([var])[vid] == 0
    # 10 s später, gleiche Leistung 5000 W
    st = p._tstate[vid]
    for s in st.values():
        s["t"] -= 10
    assert p.read([var])[vid] == pytest.approx(5000 * 10 / 3600 / 1000, rel=1e-3)
    p.disconnect()                                    # speichert
    assert store.get_setting(f"formula_state:{vid}")
    p2 = FormulaPlugin({"max_age_s": 120})
    p2.connect()
    r = p2.read([var])[vid]
    assert r >= 5000 * 10 / 3600 / 1000
    # Eingang veraltet: Summe bleibt stehen
    manager.workers[c1].values[pv]["ts"] = time.time() - 500
    assert p2.read([var])[vid] == pytest.approx(r, rel=1e-3)
    p2.disconnect()


def test_hoechstens_8_zeitfunktionen():
    from app import formula as fx
    fx.compile_formula(" + ".join(f"mean(x, {i + 1})" for i in range(8)))
    with pytest.raises(fx.FormulaError, match="Zeitfunktionen"):
        fx.compile_formula(" + ".join(f"mean(x, {i + 1})" for i in range(9)))
