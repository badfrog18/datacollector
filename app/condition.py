"""Bedingtes Aufzeichnen: Werte nur in die Datenbank schreiben, wenn eine Bedingung erfüllt ist.

Die Bedingung steht im Schreibmodus („write“) der Verbindung oder einer Variable unter "condition"
und ist ein Ausdruck in der Formel-Syntax (app/formula.py, ohne eval), z. B.

    status == "printing"
    or([K2/Druckstatus] == "printing", [K2/Druckstatus] == "paused")
    [Fronius/PAC] > 50

Ergebnis ≠ 0 = aufzeichnen. Die Bedingung der Variable ersetzt die der Verbindung („1“ = immer).
Leer = immer aufzeichnen (Standard, wie bisher). Lässt sich die Bedingung nicht auswerten (Wert fehlt,
ist veraltet, Gerät offline), wird nicht aufgezeichnet – lieber eine Lücke als Werte außerhalb des
gewünschten Zustands. Die Live-Werte, Alarme, Zähler und die Anomalie-Erkennung laufen immer weiter,
nur das Schreiben in die Ziele entfällt.

Variablennamen: [Verbindung/Variable], sonst zuerst eine Variable derselben Verbindung, sonst ein
Name, den es nur in einer Verbindung gibt. Texte werden als Text verglichen, Zahlen als Zahl.
"""
from __future__ import annotations

import time

from . import formula as fx

INDEX_TTL_S = 30        # Namensverzeichnis aller Verbindungen so lange zwischenspeichern
STALE_FACTOR = 3        # Wert einer anderen Verbindung gilt nach 3 Intervallen (+ 30 s) als veraltet


def condition_of(conn: dict, var: dict) -> str:
    """Wirksame Bedingung einer Variable (Variable ersetzt Verbindung), "" = immer aufzeichnen."""
    vc = str((var.get("write") or {}).get("condition") or "").strip()
    if vc:
        return vc
    return str((conn.get("write") or {}).get("condition") or "").strip()


def validate(text) -> None:
    """Syntax prüfen (beim Speichern). Leer ist erlaubt. Wirft fx.FormulaError."""
    if str(text or "").strip():
        if fx.time_keys(fx.compile_formula(text)):
            raise fx.FormulaError("integral/delta/mean gehen nur in berechneten Variablen")


def _coerce(val):
    """Live-Wert -> Zahl, bool -> 1/0, Text bleibt Text (außer er sieht wie eine Zahl aus)."""
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val)
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return s


class Evaluator:
    """Je Worker eine Instanz: übersetzte Bedingungen und Namensverzeichnis zwischenspeichern."""

    def __init__(self):
        self._trees: dict[str, tuple] = {}
        self._index = None
        self._index_ts = 0.0
        self._var_iv: dict[int, float] = {}

    def _tree(self, text):
        """Übersetzte Formel zu einem Bedingungstext, mit Zwischenspeicher: Geprüft wird bei jedem
        Lesezyklus."""
        t = self._trees.get(text)
        if t is None:
            if len(self._trees) > 200:
                self._trees.clear()
            t = self._trees[text] = fx.compile_formula(text)
        return t

    def _global_index(self, now):
        """Variablennamen aller Verbindungen auf IDs abbilden. Wird für INDEX_TTL_S behalten, damit nicht
        jede Prüfung die Datenbank fragt."""
        if self._index is None or now - self._index_ts > INDEX_TTL_S:
            from . import store
            by_name: dict[str, list[tuple[int, int]]] = {}
            by_full: dict[str, tuple[int, int]] = {}
            own_iv: dict[int, float] = {}
            for c in store.list_connections():
                for v in store.list_variables(c["id"]):
                    by_name.setdefault(v["name"], []).append((c["id"], v["id"]))
                    by_full[f"{c['name']}/{v['name']}"] = (c["id"], v["id"])
                    try:
                        if float(v.get("interval_s") or 0) > 0:
                            own_iv[v["id"]] = float(v["interval_s"])
                    except (TypeError, ValueError):
                        pass
            self._index, self._index_ts, self._var_iv = (by_name, by_full), now, own_iv
        return self._index

    def check(self, text: str, cid: int, own_vars: list[dict], own_values: dict, workers: dict,
              now: float | None = None) -> tuple[bool, str | None]:
        """(aufzeichnen, Grund). Grund ist None, wenn die Bedingung erfüllt ist."""
        now = time.time() if now is None else now
        try:
            tree = self._tree(text)
        except fx.FormulaError as e:
            return False, f"Bedingung: {e}"
        own = {v["name"]: v["id"] for v in own_vars}

        def lookup(name):
            """Wert einer Variable aus der Bedingung: zuerst in der eigenen Verbindung, dann in allen
            anderen. Fremde Werte dürfen nicht veraltet sein, sonst gilt die Bedingung als nicht
            auswertbar."""
            src_cid, vid = cid, own.get(name)
            if vid is None:
                by_name, by_full = self._global_index(now)
                hit = by_full.get(name)
                if hit is None:
                    ids = by_name.get(name) or []
                    if len(ids) > 1:
                        raise fx.MissingValue(f"'{name}' gibt es in mehreren Verbindungen, bitte [Verbindung/Variable]")
                    if not ids:
                        raise fx.MissingValue(f"Unbekannte Variable '{name}'")
                    hit = ids[0]
                src_cid, vid = hit
            if src_cid == cid:
                e = own_values.get(vid)
                max_age = 0.0     # eigene Werte stammen aus diesem oder dem letzten Zyklus
            else:
                w = workers.get(src_cid)
                e = w.values.get(vid) if w else None
                try:
                    iv = float((w.conn.get("interval_s") if w else 0) or 5)
                except (TypeError, ValueError):
                    iv = 5.0
                iv = max(iv, self._var_iv.get(vid, 0.0))   # eigenes Abfrageintervall der Variable (seit v0.28)
                max_age = STALE_FACTOR * iv + 30
            if not e or e.get("value") is None:
                raise fx.MissingValue(f"Kein Wert für '{name}'")
            if max_age and now - (e.get("ts") or 0) > max_age:
                raise fx.MissingValue(f"Wert von '{name}' ist veraltet")
            return _coerce(e["value"])

        try:
            r = fx.evaluate(tree, lookup)
        except fx.MissingValue as e:
            return False, f"Bedingung: {e}"
        except (ValueError, ArithmeticError) as e:
            return False, f"Bedingung: {e}"
        if isinstance(r, str):
            return (r != ""), (None if r != "" else "Bedingung nicht erfüllt")
        return (r != 0), (None if r != 0 else "Bedingung nicht erfüllt")
