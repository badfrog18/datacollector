"""Sicherer Formel-Parser für berechnete Variablen (ohne eval/exec).

Syntax
  Zahlen          12, 3.5, 1e3
  Variablen       PV_Leistung   oder  [Fronius/PAC]   oder  [Leistung L1]
                  [Verbindung/Variable] ist eindeutig; [Variable] bzw. ein bloßer Name reicht,
                  solange es den Variablennamen nur in einer Verbindung gibt.
  Texte           "printing" oder 'printing' – nur für Vergleiche (== != auch mit Textvariablen)
  Operatoren      + - * / % ^ (Potenz), Klammern, Vergleiche < <= > >= == != (Ergebnis 1 oder 0)
  Funktionen      min(a, b, …) max(…) avg(…) abs(x) round(x[, stellen]) sqrt(x) floor(x) ceil(x)
                  if(bedingung, dann, sonst)   – wertet nur den gewählten Zweig aus
                  and(a, b, …) or(a, b, …) not(x) – logisch, Ergebnis 1 oder 0; and/or werten nur so weit
                                                 aus, wie nötig (wie if)
                  default(x, ersatz)           – ersatz, wenn x fehlt, veraltet ist oder /0 ergibt
  Zeitfunktionen  integral(x)          – Summe von x · Stunden (Trapez), z. B. W -> Wh; läuft immer weiter
                  delta(x[, fenster])  – Änderung seit dem letzten Zyklus bzw. über die letzten fenster Sekunden
                  mean(x, fenster)     – zeitgewichteter Mittelwert über die letzten fenster Sekunden
                  fenster ist eine feste Zahl in Sekunden (1 s bis 31 Tage). Der Zustand (Summe, Verlauf)
                  steht in TimeContext.states und wird vom Aufrufer gespeichert (Neustart).

Die Formel wird einmal in einen Baum übersetzt (compile_formula) und je Zyklus mit einer
Nachschlage-Funktion ausgewertet (evaluate). Es gibt keine Namen, Attribute oder Aufrufe außer den
oben genannten – damit lässt sich über eine Formel kein Python-Code ausführen.
"""
from __future__ import annotations

import hashlib
import math
import re

MAX_LEN = 1000      # Zeichen je Formel
MAX_DEPTH = 40      # Verschachtelung (Klammern/Funktionen), schützt vor RecursionError
MAX_NODES = 500


class FormulaError(ValueError):
    """Syntaxfehler in der Formel."""


class MissingValue(ValueError):
    """Ein Eingangswert fehlt, ist veraltet oder keine Zahl."""


_TOKEN = re.compile(r"""
    \s*(?:
      (?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
    | "(?P<str>[^"]*)"
    | '(?P<str2>[^']*)'
    | \[(?P<ref>[^\[\]]+)\]
    | (?P<name>[A-Za-z_À-ɏ][A-Za-z0-9_.À-ɏ]*)
    | (?P<op><=|>=|==|!=|[-+*/%^(),<>])
    )""", re.VERBOSE)

# Funktion -> (min. Argumente, max. Argumente oder None)
FUNCS = {"min": (1, None), "max": (1, None), "avg": (1, None), "abs": (1, 1), "round": (1, 2),
         "sqrt": (1, 1), "floor": (1, 1), "ceil": (1, 1), "if": (3, 3), "default": (2, 2),
         "and": (1, None), "or": (1, None), "not": (1, 1),
         "integral": (1, 1), "delta": (1, 2), "mean": (2, 2)}
MAX_STR = 200       # Zeichen je Text in Anführungszeichen
TIME_FUNCS = ("integral", "delta", "mean")
MIN_WINDOW_S = 1.0
MAX_WINDOW_S = 31 * 86400.0
MAX_TIME_FUNCS = 8  # integral/delta/mean je Formel (Zustand wird gespeichert und gesichert)
BUCKETS = 240       # Auflösung des Verlaufs je Zeitfenster (begrenzt Speicher und gespeicherten Zustand)


def _tokenize(text: str) -> list[tuple[str, str]]:
    """Text in (Art, Wert) zerlegen: num, ref ([Variable]), str, name und op; am Ende steht immer „end“."""
    out, pos, text = [], 0, text.rstrip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise FormulaError(f"Unerwartetes Zeichen an Stelle {pos + 1}: {text[pos:pos + 10]!r}")
        kind = m.lastgroup
        val = m.group(kind)
        if kind == "str2":
            kind = "str"
        if kind == "str" and len(val) > MAX_STR:
            raise FormulaError(f"Text zu lang (max. {MAX_STR} Zeichen)")
        if kind == "ref":
            val = val.strip()
            if not val:
                raise FormulaError("Leerer Variablenname []")
        out.append((kind, val))
        pos = m.end()
    out.append(("end", ""))
    return out


class _Parser:
    """Rekursiver Abstieg, je Vorrangstufe eine Methode: cmp, add, mul, unary, power, atom. Liefert einen
    Baum aus Tupeln. Größe und Tiefe sind begrenzt, weil Formeln von Benutzern kommen."""

    def __init__(self, text: str):
        self.toks = _tokenize(text)
        self.i = 0
        self.depth = 0
        self.nodes = 0

    def peek(self, val=None):
        """Nächstes Zeichen ansehen; mit val: Ist es dieser Operator?"""
        kind, v = self.toks[self.i]
        return v == val and kind == "op" if val is not None else (kind, v)

    def take(self):
        """Nächstes Zeichen verbrauchen."""
        t = self.toks[self.i]
        self.i += 1
        return t

    def expect(self, val):
        """Diesen Operator verlangen und verbrauchen, sonst Fehler mit Klartext."""
        if not self.peek(val):
            kind, v = self.toks[self.i]
            raise FormulaError(f"'{val}' erwartet, gefunden: {v or 'Ende der Formel'}")
        self.i += 1

    def node(self, *n):
        """Knoten anlegen und mitzählen (Grenze MAX_NODES)."""
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise FormulaError("Formel zu lang")
        return n

    def parse(self):
        """Ganze Formel lesen; danach darf nichts mehr folgen."""
        n = self.cmp()
        if self.toks[self.i][0] != "end":
            raise FormulaError(f"Unerwartet: {self.toks[self.i][1]}")
        return n

    def cmp(self):
        """Vergleich, niedrigster Vorrang. Nur einer je Ebene: a < b < c ist ein Fehler."""
        left = self.add()
        kind, v = self.peek()
        if kind == "op" and v in ("<", "<=", ">", ">=", "==", "!="):
            self.take()
            left = self.node("cmp", v, left, self.add())
        return left

    def add(self):
        """Plus und Minus, linksassoziativ."""
        left = self.mul()
        while self.peek("+") or self.peek("-"):
            op = self.take()[1]
            left = self.node("bin", op, left, self.mul())
        return left

    def mul(self):
        """Mal, geteilt und Rest, linksassoziativ."""
        left = self.unary()
        while self.peek("*") or self.peek("/") or self.peek("%"):
            op = self.take()[1]
            left = self.node("bin", op, left, self.unary())
        return left

    def unary(self):
        """Vorzeichen. Bindet schwächer als die Potenz."""
        if self.peek("-") or self.peek("+"):
            op = self.take()[1]
            self._enter()
            n = self.unary()
            self.depth -= 1
            return self.node("neg", n) if op == "-" else n
        return self.power()

    def power(self):
        """Potenz, bindet am stärksten."""
        base = self.atom()
        if self.peek("^"):
            self.take()
            self._enter()
            exp = self.unary()      # rechtsassoziativ: 2^3^2 = 2^9, -2^2 = -4
            self.depth -= 1
            return self.node("bin", "^", base, exp)
        return base

    def _enter(self):
        """Verschachtelungstiefe zählen, sonst könnte eine Formel mit tausenden Klammern den Python-Stapel
        sprengen."""
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise FormulaError("Formel zu tief verschachtelt")

    def atom(self):
        """Zahl, Variable, Text, Klammer oder Funktionsaufruf; prüft auch die Anzahl der Argumente."""
        kind, v = self.take()
        if kind == "num":
            return self.node("num", float(v))
        if kind == "ref":
            return self.node("ref", v)
        if kind == "str":
            return self.node("str", v)
        if kind == "name":
            if self.peek("("):
                f = v.lower()
                if f not in FUNCS:
                    raise FormulaError(f"Unbekannte Funktion: {v}")
                self.take()
                self._enter()
                args = []
                if not self.peek(")"):
                    args.append(self.cmp())
                    while self.peek(","):
                        self.take()
                        args.append(self.cmp())
                self.expect(")")
                self.depth -= 1
                lo, hi = FUNCS[f]
                if len(args) < lo or (hi is not None and len(args) > hi):
                    raise FormulaError(f"Falsche Anzahl Argumente für {f}()")
                if f in TIME_FUNCS and len(args) > 1:
                    w = args[1]
                    if w[0] != "num":
                        raise FormulaError(f"Zeitfenster von {f}() muss eine feste Zahl in Sekunden sein")
                    if not MIN_WINDOW_S <= w[1] <= MAX_WINDOW_S:
                        raise FormulaError(f"Zeitfenster von {f}() muss zwischen 1 und {int(MAX_WINDOW_S)} s liegen")
                return self.node("call", f, tuple(args))
            return self.node("ref", v)
        if kind == "op" and v == "(":
            self._enter()
            n = self.cmp()
            self.expect(")")
            self.depth -= 1
            return n
        raise FormulaError(f"Wert erwartet, gefunden: {v or 'Ende der Formel'}")


def compile_formula(text) -> tuple:
    """Formeltext -> Baum. Wirft FormulaError mit verständlicher Meldung."""
    text = str(text or "").strip()
    if not text:
        raise FormulaError("Formel ist leer")
    if len(text) > MAX_LEN:
        raise FormulaError(f"Formel zu lang (max. {MAX_LEN} Zeichen)")
    tree = _Parser(text).parse()
    if len(time_keys(tree)) > MAX_TIME_FUNCS:
        raise FormulaError(f"Höchstens {MAX_TIME_FUNCS} Zeitfunktionen (integral/delta/mean) je Formel")
    return tree


def references(tree) -> list[str]:
    """Alle Variablennamen einer Formel (Reihenfolge wie im Text, ohne Doppelte)."""
    out: list[str] = []

    def walk(n):
        if n[0] == "ref":
            if n[1] not in out:
                out.append(n[1])
        elif n[0] in ("bin", "cmp"):
            walk(n[2])
            walk(n[3])
        elif n[0] == "neg":
            walk(n[1])
        elif n[0] == "call":
            for a in n[2]:
                walk(a)
    walk(tree)
    return out


def _finite(x: float) -> float:
    """Ergebnis prüfen: NaN und unendlich sollen nicht in der Datenbank landen."""
    if math.isnan(x) or math.isinf(x):
        raise ValueError("Ergebnis ist keine endliche Zahl")
    return x


def _no_text(x) -> float:
    """Text in einer Rechnung ablehnen, statt ihn still zu verketten oder zu vervielfachen."""
    if isinstance(x, str):
        raise ValueError(f"Mit Text kann nicht gerechnet werden: {x[:40]!r}")
    return x


def evaluate(tree, lookup, ctx: "TimeContext | None" = None) -> float:
    """Wertet den Baum aus. lookup(name) -> float (oder Text, wenn der Aufrufer Texte zulässt) bzw.
    wirft MissingValue. Texte sind nur in == und != erlaubt, sonst ValueError.
    ctx hält den Zustand der Zeitfunktionen; ohne ctx sind sie nicht erlaubt.
    Division durch 0 -> ZeroDivisionError, Überlauf -> OverflowError/ValueError."""
    t = tree[0]
    if t == "num" or t == "str":
        return tree[1]
    if t == "ref":
        return lookup(tree[1])
    if t == "neg":
        return -_no_text(evaluate(tree[1], lookup, ctx))
    if t == "bin":
        op, a, b = tree[1], _no_text(evaluate(tree[2], lookup, ctx)), _no_text(evaluate(tree[3], lookup, ctx))
        if op == "+":
            r = a + b
        elif op == "-":
            r = a - b
        elif op == "*":
            r = a * b
        elif op == "/":
            if b == 0:
                raise ZeroDivisionError("Division durch 0")
            r = a / b
        elif op == "%":
            if b == 0:
                raise ZeroDivisionError("Division durch 0")
            r = math.fmod(a, b)
        else:  # ^
            r = math.pow(a, b)   # float: keine riesigen Ganzzahlen, Überlauf -> OverflowError
        return _finite(r)
    if t == "cmp":
        op, a, b = tree[1], evaluate(tree[2], lookup, ctx), evaluate(tree[3], lookup, ctx)
        if isinstance(a, str) or isinstance(b, str):
            if op not in ("==", "!="):
                raise ValueError(f"Texte nur mit == oder != vergleichen, nicht mit {op}")
            # Text gegen Text exakt, Text gegen Zahl ist immer ungleich
            eq = isinstance(a, str) and isinstance(b, str) and a == b
            return 1.0 if eq == (op == "==") else 0.0
        return 1.0 if {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b,
                       "==": a == b, "!=": a != b}[op] else 0.0
    f, args = tree[1], tree[2]
    if f == "if":
        return evaluate(args[1] if _no_text(evaluate(args[0], lookup, ctx)) != 0 else args[2], lookup, ctx)
    if f == "and":
        return 1.0 if all(_no_text(evaluate(a, lookup, ctx)) != 0 for a in args) else 0.0
    if f == "or":
        return 1.0 if any(_no_text(evaluate(a, lookup, ctx)) != 0 for a in args) else 0.0
    if f == "default":
        try:
            return evaluate(args[0], lookup, ctx)
        except (MissingValue, ArithmeticError, ValueError):
            return evaluate(args[1], lookup, ctx)
    if f in TIME_FUNCS:
        if ctx is None:
            raise FormulaError(f"{f}() geht nur in berechneten Variablen")
        try:
            x, err = _no_text(evaluate(args[0], lookup, ctx)), None
        except FormulaError:
            raise
        except (MissingValue, ArithmeticError, ValueError) as e:
            x, err = None, e
        key = time_key(tree)
        if f == "integral":
            return ctx.integral(key, x, err)
        if f == "mean":
            return ctx.mean(key, x, err, args[1][1])
        return ctx.delta(key, x, err, args[1][1] if len(args) > 1 else None)
    vals = [_no_text(evaluate(a, lookup, ctx)) for a in args]
    if f == "not":
        return 1.0 if vals[0] == 0 else 0.0
    if f == "min":
        return min(vals)
    if f == "max":
        return max(vals)
    if f == "avg":
        return sum(vals) / len(vals)
    if f == "abs":
        return abs(vals[0])
    if f == "round":
        nd = int(max(0, min(10, vals[1]))) if len(vals) > 1 else 0
        return float(round(vals[0], nd))
    if f == "sqrt":
        if vals[0] < 0:
            raise ValueError("Wurzel aus negativer Zahl")
        return math.sqrt(vals[0])
    if f == "floor":
        return float(math.floor(vals[0]))
    if f == "ceil":
        return float(math.ceil(vals[0]))
    raise FormulaError(f"Unbekannte Funktion: {f}")  # pragma: no cover


# ---------------------------------------------------------------- Zeitfunktionen

def time_key(node) -> str:
    """Stabiler Schlüssel je Zeitfunktion: hängt nur von Funktion und Argumenten ab. Wird der Rest der
    Formel geändert, bleibt z. B. die Summe von integral() erhalten; ändert sich das Argument, beginnt sie neu."""
    return f"{node[1]}:{hashlib.sha1(repr(node).encode()).hexdigest()[:16]}"


def time_keys(tree) -> set[str]:
    """Schlüssel aller Zeitfunktionen einer Formel (auch in nicht gewählten if-Zweigen)."""
    out: set[str] = set()

    def walk(n):
        if n[0] in ("bin", "cmp"):
            walk(n[2])
            walk(n[3])
        elif n[0] == "neg":
            walk(n[1])
        elif n[0] == "call":
            if n[1] in TIME_FUNCS:
                out.add(time_key(n))
            for a in n[2]:
                walk(a)
    walk(tree)
    return out


def _num(x):
    """Echte Zahl (kein Bool, nicht NaN oder unendlich)?"""
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def clean_states(states, keys=None) -> dict:
    """Geladene Zustände prüfen; nur Schlüssel aus keys behalten (Formel geändert -> Altes verwerfen)."""
    if not isinstance(states, dict):
        return {}
    return {k: _clean_state(v) for k, v in states.items() if isinstance(k, str) and (keys is None or k in keys)}


def _clean_state(st) -> dict:
    """Gespeicherten Zustand prüfen (Datei/DB könnte beschädigt sein) -> sonst leer beginnen."""
    if not isinstance(st, dict):
        return {}
    out = {k: float(st[k]) for k in ("x", "t", "sum", "d") if _num(st.get(k))}
    for k in ("b", "p"):
        lst = st.get(k)
        if isinstance(lst, list):
            out[k] = [list(map(float, e)) for e in lst[-(BUCKETS + 2):]
                      if isinstance(e, list) and len(e) == (3 if k == "b" else 2) and all(_num(v) for v in e)]
    return out


class TimeContext:
    """Zustand der Zeitfunktionen einer Formel-Variable.

    states: {schlüssel: zustand}, JSON-fähig, vom Aufrufer zu laden/speichern.
    gap:    längere Lücken zwischen zwei Werten (Gerät offline, Neustart) werden nicht überbrückt:
            integral() zählt sie nicht mit, mean() lässt sie aus, delta(x, fenster) liefert keinen Wert.
    """

    def __init__(self, states: dict | None = None, now: float | None = None, gap: float = 300.0):
        import time
        self.states = states if states is not None else {}
        self.now = time.time() if now is None else float(now)
        self.gap = float(gap) if gap and gap > 0 else float("inf")
        self.changed = False

    def _get(self, key) -> dict:
        """Zustand einer Zeitfunktion, bei Bedarf leer angelegt."""
        st = self.states.get(key)
        if not isinstance(st, dict):
            st = self.states[key] = {}
        return st

    def integral(self, key, x, err=None) -> float:
        """Laufende Summe x · Δt in Stunden. Fehlt x, bleibt die Summe stehen (Zähler ohne Zuwachs)."""
        st = self._get(key)
        if x is None:
            if "sum" in st:
                return st["sum"]
            raise err or MissingValue("Kein Wert")
        now = self.now
        total = st.get("sum", 0.0)
        if "t" in st and "x" in st:
            dt = now - st["t"]
            if dt <= 0 and dt > -1:      # gleicher Zyklus: nichts hinzufügen
                return total
            if 0 < dt <= self.gap:
                total = _finite(total + (st["x"] + x) / 2 * dt / 3600)
        st.update(sum=total, x=x, t=now)
        self.changed = True
        return total

    def delta(self, key, x, err=None, window=None) -> float:
        """Ohne fenster: Änderung seit dem vorigen Wert. Mit fenster: x jetzt − x vor fenster Sekunden."""
        if x is None:
            raise err or MissingValue("Kein Wert")
        st = self._get(key)
        now = self.now
        if window is None:
            prev, pt = st.get("x"), st.get("t")
            if pt is not None and abs(now - pt) < 1e-9:   # gleicher Zyklus
                if "d" in st:
                    return st["d"]
                raise MissingValue("delta(): noch kein Vorwert")
            st.pop("d", None)
            st.update(x=x, t=now)
            self.changed = True
            if prev is None or pt is None or not 0 < now - pt <= self.gap:
                raise MissingValue("delta(): noch kein Vorwert")
            st["d"] = _finite(x - prev)
            return st["d"]
        pts = st.setdefault("p", [])
        step = window / BUCKETS
        if pts and now < pts[-1][0]:     # Uhr zurückgestellt
            pts.clear()
        if not pts or now - pts[-1][0] >= step:
            pts.append([now, x])
            self.changed = True
        target = now - window
        # nur den jüngsten Punkt vor dem Fenster behalten
        while len(pts) > 1 and pts[1][0] <= target:
            pts.pop(0)
        ref = pts[0]
        if ref[0] > target + step + 1:
            raise MissingValue("delta(): Zeitfenster noch nicht gefüllt")
        if target - ref[0] > max(self.gap, step + 1):
            raise MissingValue("delta(): Lücke am Anfang des Zeitfensters")
        return _finite(x - ref[1])

    def mean(self, key, x, err=None, window=60.0) -> float:
        """Zeitgewichteter Mittelwert (Trapez) über die letzten fenster Sekunden, Lücken ausgelassen."""
        st = self._get(key)
        now = self.now
        bw = window / BUCKETS
        b = st.setdefault("b", [])
        if b and now < b[-1][0]:
            b.clear()
            st.pop("t", None)
        if x is not None:
            if "t" in st and "x" in st:
                dt = now - st["t"]
                if 0 < dt <= self.gap:
                    t0 = math.floor(now / bw) * bw
                    if b and b[-1][0] == t0:
                        b[-1][1] += (st["x"] + x) / 2 * dt
                        b[-1][2] += dt
                    else:
                        b.append([t0, (st["x"] + x) / 2 * dt, dt])
            if st.get("t") != now:
                st.update(x=x, t=now)
                self.changed = True
        lo = now - window
        while b and b[0][0] + bw <= lo:
            b.pop(0)
        s = sum(e[1] for e in b)
        w = sum(e[2] for e in b)
        if w > 0:
            return _finite(s / w)
        if x is not None:
            return x            # erster Wert: Mittel über einen Punkt
        raise err or MissingValue("Kein Wert im Zeitfenster")
