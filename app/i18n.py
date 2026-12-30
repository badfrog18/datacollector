"""Übersetzungen.

Quelltexte sind deutsch. Je Sprache gibt es eine Datei app/static/lang/<code>.json mit
{"_name": "English", "<deutscher Text>": "<Übersetzung>", ...}. Platzhalter {0}, {1} … stehen für
eingesetzte Werte (Namen, Zahlen, Fehlermeldungen). Fehlt ein Text, gilt Englisch, dann Deutsch.
Die Weboberfläche übersetzt im Browser (static/i18n.js); hier für Meldungen aus Python
(Benachrichtigungen, Windows-Menü).
"""
from __future__ import annotations

import json
import os
import re
import threading

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "lang")
CODE_RX = re.compile(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")
SOURCE = "de"
_lock = threading.Lock()
_cache: dict[str, dict] = {}


def languages() -> dict[str, str]:
    """{code: Name in der eigenen Sprache}, Deutsch immer dabei."""
    out = {SOURCE: "Deutsch"}
    try:
        files = sorted(os.listdir(DIR))
    except OSError:
        files = []
    for f in files:
        code = f[:-5]
        if f.endswith(".json") and CODE_RX.match(code) and code != SOURCE:
            out[code] = _load(code).get("_name") or code
    return out


def _load(code: str) -> dict:
    """Sprachdatei laden und im Speicher behalten. Fehlt sie oder ist sie defekt: leer, dann bleibt der
    deutsche Text."""
    if not CODE_RX.match(code or ""):
        return {}
    with _lock:
        if code not in _cache:
            try:
                with open(os.path.join(DIR, code + ".json"), encoding="utf-8") as f:
                    d = json.load(f)
                _cache[code] = {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, str)}
            except (OSError, ValueError):
                _cache[code] = {}
        return _cache[code]


def _patterns(code: str):
    """Texte mit Platzhaltern als Suchmuster, damit auch fertig eingesetzte Meldungen („Port 502 zu“)
    übersetzbar sind. Lange Muster zuerst, sie sind genauer."""
    key = "\x00pat:" + code
    with _lock:
        if key in _cache:
            return _cache[key]
    pats = []
    for k, v in _load(code).items():
        if "{0}" in k and len(re.sub(r"\{\d+\}|[\W\d_]", "", k)) >= 3:
            parts = re.split(r"\{(\d+)\}", k)   # Text, Nummer, Text, Nummer, …, Text
            if len(set(parts[1::2])) == len(parts[1::2]):
                pats.append((parts[0::2], parts[1::2], v, len(k)))
    pats.sort(key=lambda p: -p[3])
    with _lock:
        _cache[key] = pats
    return pats


def _fit(lits: list[str], nums: list[str], text: str) -> dict | None:
    """Passt text auf die festen Teile lits mit beliebigem Text (mindestens ein Zeichen) dazwischen? -> {Nummer: Text}.

    Sucht jeden festen Teil an der frühesten Stelle, wie ein Regex mit „.+?“, aber ohne Zurückgehen: Dessen Aufwand
    wuchs bei langen Gerätetexten quadratisch und hielt den ganzen Prozess an."""
    if not text.startswith(lits[0]) or not text.endswith(lits[-1]):
        return None
    out, pos, end = {}, len(lits[0]), len(text) - len(lits[-1])
    for num, lit in zip(nums[:-1], lits[1:-1]):
        i = text.find(lit, pos + 1, end)
        if i < 0:
            return None
        out[num] = text[pos:i]
        pos = i + len(lit)
    if pos >= end:
        return None
    out[nums[-1]] = text[pos:end]
    return out


def _look(text: str, code: str, depth: int = 0):
    """Übersetzung suchen: erst wörtlich, dann über Muster. Eingesetzte Teile werden ebenfalls übersetzt,
    höchstens drei Ebenen tief."""
    d = _load(code)
    if text in d:
        return d[text]
    if depth > 2:
        return None
    for lits, nums, tpl, _ in _patterns(code):
        m = _fit(lits, nums, text)
        if m:
            def sub(mm):
                g = m.get(mm.group(1))
                if g is None:
                    return mm.group(0)
                t = _look(g, code, depth + 1)
                return t if t is not None else g
            return re.sub(r"\{(\d+)\}", sub, tpl)
    return None


def tr(text: str, lang: str | None = None) -> str:
    """Deutschen Text in die Sprache übersetzen (zeilenweise, Rest bleibt deutsch)."""
    lang = (lang or "").strip()
    if not text or not lang or lang == SOURCE:
        return text
    text = str(text)
    if "\n" in text:   # mehrzeilige Schlüssel (z. B. Störungsmeldungen) zuerst als Ganzes
        core = text.strip()
        for code in (lang, "en"):
            r = _look(core, code)
            if r is not None:
                return text.replace(core, r, 1)
    out = []
    for line in text.split("\n"):
        core = line.strip()
        r = None
        if core:
            for code in (lang, "en"):
                r = _look(core, code)
                if r is not None:
                    break
        out.append(line.replace(core, r, 1) if r is not None else line)
    return "\n".join(out)


def known(lang: str) -> str:
    """Sprachcode aus einer Anfrage prüfen; unbekannte ergeben Deutsch."""
    return lang if lang in languages() else SOURCE


def system_lang() -> str:
    """Sprache des Betriebssystems (für das Windows-Menü), passend zu den vorhandenen Dateien."""
    code = ""
    try:
        if os.name == "nt":
            import ctypes
            import locale
            code = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "")
        else:
            code = os.environ.get("LANG", "")
    except Exception:
        code = ""
    code = code.split(".")[0].split("_")[0].lower()
    return code if code in languages() else ("de" if not code else "en")
