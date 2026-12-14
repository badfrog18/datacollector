"""Berechnete Variablen: Werte aus Formeln über Variablen anderer Verbindungen (ohne eval).

Eine Verbindung dieses Typs liest kein Gerät, sondern rechnet in ihrem Intervall mit den zuletzt
gelesenen Werten (nach Faktor/Offset und Zähler-Bereinigung) der anderen Verbindungen. Ergebnisse
laufen danach wie normale Variablen durch Faktor/Offset, Schreibmodus, Zähler und Ziele.
Syntax: siehe app/formula.py.
"""
from __future__ import annotations

import time

from .. import formula as fx
from .base import ConnectionPlugin, Field

HELP = ("z. B. max(0, [Fronius/PAC] - [Zähler/Einspeisung]). Variablen als Name oder [Verbindung/Variable]; "
        "+ - * / % ^ ( ), Vergleiche, min max avg abs round sqrt floor ceil, if(b, x, y), "
        "default(x, ersatz) für fehlende Werte oder Division durch 0")


class FormulaPlugin(ConnectionPlugin):
    type_id = "formula"
    label = "Berechnet (Formel)"
    description = ("Berechnet Variablen aus Werten anderer Verbindungen, z. B. Eigenverbrauch = PV − Einspeisung. "
                   "Fehlt ein Wert, ist er veraltet oder wird durch 0 geteilt, wird nichts geschrieben.")
    connection_fields = [
        Field("max_age_s", "Max. Alter der Eingangswerte (s)", "number", 120,
              help="Ältere Werte gelten als fehlend (z. B. Gerät offline). 0 = unbegrenzt"),
    ]
    variable_fields = [
        Field("formula", "Formel", "textarea", "", required=True, help=HELP),
    ]

    def connect(self):
        self._trees: dict[str, tuple] = {}

    def disconnect(self):
        pass

    def endpoint(self):
        return None  # kein Netzwerk: Verbindungstest überspringt DNS/Ping/Port

    @classmethod
    def validate_variable(cls, params: dict) -> None:
        fx.compile_formula(params.get("formula"))

    def _tree(self, text):
        t = self._trees.get(text)
        if t is None:
            t = self._trees[text] = fx.compile_formula(text)
        return t

    def _index(self):
        """name -> [vid, ...] und "verbindung/variable" -> vid, dazu die aktuellen Werte aller Verbindungen."""
        from .. import store
        from ..collector import manager
        by_name: dict[str, list[int]] = {}
        by_full: dict[str, int] = {}
        for c in store.list_connections():
            for v in store.list_variables(c["id"]):
                by_name.setdefault(v["name"], []).append(v["id"])
                by_full[f"{c['name']}/{v['name']}"] = v["id"]
        values: dict[int, dict] = {}
        for w in list(manager.workers.values()):
            values.update(w.values)
        return by_name, by_full, values

    def read(self, variables):
        by_name, by_full, values = self._index()
        try:
            max_age = max(0.0, float(self.params.get("max_age_s") or 0))
        except (TypeError, ValueError):
            max_age = 120.0
        now = time.time()
        fresh: dict[int, float] = {}   # in diesem Zyklus berechnet: Formeln dürfen aufeinander aufbauen

        def lookup(name):
            vid = by_full.get(name)
            if vid is None:
                ids = by_name.get(name) or []
                if len(ids) > 1:
                    raise fx.MissingValue(f"'{name}' gibt es in mehreren Verbindungen, bitte [Verbindung/Variable]")
                if not ids:
                    raise fx.MissingValue(f"Unbekannte Variable '{name}'")
                vid = ids[0]
            if vid in fresh:
                return fresh[vid]
            if vid in own:  # Formel derselben Verbindung: zuerst berechnen, egal in welcher Reihenfolge
                if vid in stack:
                    raise fx.MissingValue(f"Zirkelbezug über '{name}'")
                r = calc(own[vid])
                if isinstance(r, Exception):
                    raise fx.MissingValue(f"Kein Wert für '{name}' ({r})")
                return r
            e = values.get(vid)
            if not e or e.get("value") is None:
                raise fx.MissingValue(f"Kein Wert für '{name}'" + (f" ({e['error']})" if e and e.get("error") else ""))
            if max_age and now - (e.get("ts") or 0) > max_age:
                raise fx.MissingValue(f"Wert von '{name}' ist veraltet")
            val = e["value"]
            if isinstance(val, bool):
                return 1.0 if val else 0.0
            if isinstance(val, (int, float)):
                return float(val)
            try:
                return float(str(val).replace(",", "."))
            except ValueError:
                raise fx.MissingValue(f"'{name}' ist keine Zahl") from None

        own = {v["id"]: v for v in variables}
        stack: set[int] = set()
        out: dict[int, object] = {}

        def calc(v):
            vid = v["id"]
            if vid in out:
                return out[vid]
            stack.add(vid)
            try:
                r = fresh[vid] = fx.evaluate(self._tree(v.get("formula")), lookup)
            except fx.FormulaError as e:
                r = ValueError(f"Formel: {e}")
            except ZeroDivisionError:
                r = ValueError("Division durch 0")
            except OverflowError:
                r = ValueError("Ergebnis zu groß")
            except (ValueError, ArithmeticError) as e:
                r = ValueError(str(e))
            finally:
                stack.discard(vid)
            out[vid] = r
            return r

        for v in variables:
            calc(v)
        return out
