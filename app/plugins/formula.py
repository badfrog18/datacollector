"""Berechnete Variablen: Werte aus Formeln über Variablen anderer Verbindungen (ohne eval).

Eine Verbindung dieses Typs liest kein Gerät, sondern rechnet in ihrem Intervall mit den zuletzt
gelesenen Werten (nach Faktor/Offset und Zähler-Bereinigung) der anderen Verbindungen. Ergebnisse
laufen danach wie normale Variablen durch Faktor/Offset, Schreibmodus, Zähler und Ziele.
Syntax: siehe app/formula.py.
"""
from __future__ import annotations

import logging
import math
import threading
import time

from .. import formula as fx
from .base import ConnectionPlugin, Field

log = logging.getLogger(__name__)
SAVE_EVERY_S = 60   # Zustand der Zeitfunktionen so oft sichern (und beim Stoppen)

HELP = ("z. B. max(0, [Fronius/PAC] - [Zähler/Einspeisung]). Variablen als Name oder [Verbindung/Variable]; "
        "+ - * / % ^ ( ), Vergleiche, min max avg abs round sqrt floor ceil, if(b, x, y), "
        "default(x, ersatz) für fehlende Werte oder Division durch 0. Zeitbezug: integral(x) = x · Stunden "
        "(W -> Wh), delta(x) bzw. delta(x, sekunden), mean(x, sekunden)")


class FormulaPlugin(ConnectionPlugin):
    """Rechnet statt zu lesen: Die „Geräte“ sind die aktuellen Werte der anderen Verbindungen."""

    type_id = "formula"
    label = "Berechnet (Formel)"
    _var_iv: dict = {}   # vid -> eigenes Abfrageintervall der Eingänge (aus _index)
    description = ("Berechnet Variablen aus Werten anderer Verbindungen, z. B. Eigenverbrauch = PV − Einspeisung. "
                   "Fehlt ein Wert, ist er veraltet oder wird durch 0 geteilt, wird nichts geschrieben.")
    connection_fields = [
        Field("max_age_s", "Max. Alter der Eingangswerte (s)", "number", 120,
              help="Ältere Werte gelten als fehlend (z. B. Gerät offline). 0 = unbegrenzt"),
        Field("max_gap_s", "Max. Lücke für integral/delta/mean (s)", "number", 300,
              help="Längere Pausen zwischen zwei Werten (Ausfall, Neustart) werden nicht überbrückt. 0 = unbegrenzt"),
    ]
    variable_fields = [
        Field("formula", "Formel", "textarea", "", required=True, help=HELP),
    ]

    def connect(self):
        """Nichts zu verbinden, nur Zwischenspeicher und Zustände anlegen."""
        self._lock = threading.RLock()         # read() im Worker-Thread, flush() auch aus stop_all()
        self._trees: dict[str, tuple] = {}
        self._tstate: dict[int, dict] = {}     # vid -> {schlüssel: zustand} der Zeitfunktionen
        self._tkeys: dict[int, str] = {}       # vid -> Formeltext, für den der Zustand geladen wurde
        self._saved: dict[int, float] = {}
        self._dirty: set[int] = set()
        self._tk: dict[str, bool] = {}         # Formeltext -> enthält Zeitfunktionen

    def disconnect(self):
        self.flush()

    @staticmethod
    def _skey(vid) -> str:
        """Einstellung, in der der Zustand von integral/delta/mean einen Neustart übersteht."""
        return f"formula_state:{int(vid)}"

    def _time_state(self, vid: int, text: str, tree) -> dict:
        """Zustand der Zeitfunktionen einer Variable; beim ersten Mal bzw. nach Formeländerung aus der DB."""
        if self._tkeys.get(vid) != text:
            from .. import store
            keys = fx.time_keys(tree)
            st = self._tstate.get(vid)
            if st is None:
                try:
                    st = store.get_setting(self._skey(vid), None)
                except Exception as e:
                    log.warning("Zustand der Formel %s nicht lesbar: %s", vid, e)
                    st = None
            self._tstate[vid] = fx.clean_states(st, keys)
            self._tkeys[vid] = text
        return self._tstate[vid]

    def _save(self, vid: int, force=False):
        """Zustand speichern, ohne force höchstens alle SAVE_EVERY_S Sekunden."""
        now = time.time()
        if vid not in self._dirty or (not force and now - self._saved.get(vid, 0) < SAVE_EVERY_S):
            return
        from .. import store
        try:
            if store.get_variable(vid) is None:   # inzwischen gelöscht: der Zustand bliebe für immer liegen
                self._dirty.discard(vid)
                return
            store.set_setting(self._skey(vid), self._tstate.get(vid) or {})
            self._saved[vid] = now
            self._dirty.discard(vid)
        except Exception as e:   # nur für Neustarts wichtig, nächster Versuch beim nächsten Zyklus
            log.warning("Zustand der Formel %s nicht gespeichert: %s", vid, e)

    def flush(self):
        """Alle geänderten Zustände sofort speichern (Stopp oder Programmende)."""
        lock = getattr(self, "_lock", None)
        if lock is None:
            return
        with lock:
            for vid in list(self._dirty):
                self._save(vid, True)

    def endpoint(self):
        return None  # kein Netzwerk: Verbindungstest überspringt DNS/Ping/Port

    @classmethod
    def validate_variable(cls, params: dict) -> None:
        fx.compile_formula(params.get("formula"))

    def _tree(self, text):
        """Übersetzte Formel, mit Zwischenspeicher."""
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
        var_iv: dict[int, float] = {}
        for c in store.list_connections():
            for v in store.list_variables(c["id"]):
                by_name.setdefault(v["name"], []).append(v["id"])
                by_full[f"{c['name']}/{v['name']}"] = v["id"]
                try:
                    if float(v.get("interval_s") or 0) > 0:
                        var_iv[v["id"]] = float(v["interval_s"])
                except (TypeError, ValueError):
                    pass
        values: dict[int, dict] = {}
        for w in list(manager.workers.values()):
            values.update(w.values)
        self._var_iv = var_iv
        return by_name, by_full, values

    def read(self, variables):
        with self._lock:
            return self._read(variables)

    def _read(self, variables):
        """Formeln berechnen. Ein fehlender oder veralteter Wert macht nur die betroffene Formel ungültig."""
        by_name, by_full, values = self._index()
        try:
            max_age = max(0.0, float(self.params.get("max_age_s") or 0))
        except (TypeError, ValueError):
            max_age = 120.0
        try:
            p = self.params.get("max_gap_s")
            gap = max(0.0, float(300 if p is None or p == "" else p))
        except (TypeError, ValueError):
            gap = 300.0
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
            # Eingang mit eigenem, längerem Abfrageintervall: erst nach 3 verpassten Abfragen veraltet
            limit = max(max_age, 3 * self._var_iv[vid] + 30) if max_age and vid in self._var_iv else max_age
            if limit and now - (e.get("ts") or 0) > limit:
                raise fx.MissingValue(f"Wert von '{name}' ist veraltet")
            val = e["value"]
            if isinstance(val, bool):
                return 1.0 if val else 0.0
            try:
                x = float(val if isinstance(val, (int, float)) else str(val).replace(",", "."))
            except (ValueError, OverflowError):
                x = math.nan
            if not math.isfinite(x):   # auch „nan“/„inf“ vom Gerät: mean() und integral() blieben sonst dauerhaft ungültig
                raise fx.MissingValue(f"'{name}' ist keine Zahl")
            return x

        own = {v["id"]: v for v in variables}
        stack: set[int] = set()
        out: dict[int, object] = {}

        def calc(v):
            vid = v["id"]
            if vid in out:
                return out[vid]
            stack.add(vid)
            ctx = None
            try:
                text = v.get("formula")
                tree = self._tree(text)
                if text not in self._tk:
                    self._tk[text] = bool(fx.time_keys(tree))
                if self._tk[text]:
                    ctx = fx.TimeContext(self._time_state(vid, text, tree), now, gap)
                r = fresh[vid] = fx.evaluate(tree, lookup, ctx)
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
                if ctx is not None and ctx.changed:
                    self._dirty.add(vid)
                    self._save(vid)
            out[vid] = r
            return r

        for v in variables:
            calc(v)
        return out
