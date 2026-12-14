"""Einheit je Variable (W, kWh, °C …): Prüfung, Vorschläge und Erkennung aus Bezeichnungen."""
from __future__ import annotations

import re

MAX_LEN = 16
#: Erlaubt: alles außer HTML-Sonderzeichen, Anführungszeichen, Klammern und Steuerzeichen
PATTERN = r"^[^<>&\"'\[\]{}\\\x00-\x1f]*$"
_OK = re.compile(PATTERN)

#: Vorschläge in der Oberfläche (datalist) und bekannte Einheiten für die Erkennung aus Bezeichnungen
COMMON = ["W", "kW", "MW", "VA", "kVA", "var", "kvar", "Wh", "kWh", "MWh", "V", "mV", "kV", "A", "mA", "Hz",
          "%", "°C", "K", "°F", "bar", "mbar", "hPa", "Pa", "m³", "m³/h", "l", "l/min", "l/h", "kg", "g",
          "m", "cm", "mm", "km", "km/h", "m/s", "lx", "ppm", "s", "min", "h", "d", "rpm", "dB", "dBm",
          "Ω", "kΩ", "µS/cm", "W/m²", "€", "ct/kWh", "B", "kB", "MB", "GB", "TB", "bit/s", "Mbit/s"]
_KNOWN = {u.lower(): u for u in COMMON + ["kvarh", "varh", "°", "m3", "m3/h"]}
_KNOWN["lux"] = "lx"


def clean(unit) -> str:
    """Einheit prüfen und kürzen. Ungültige Zeichen -> ValueError."""
    u = str(unit if unit is not None else "").strip()
    if len(u) > MAX_LEN:
        raise ValueError(f"Einheit zu lang (max. {MAX_LEN} Zeichen)")
    if not _OK.match(u):
        raise ValueError("Einheit enthält unzulässige Zeichen")
    return u


def safe(unit) -> str:
    """Wie clean(), aber ungültige Werte (z. B. aus alten Exporten) einfach verwerfen."""
    try:
        return clean(unit)
    except ValueError:
        return ""


_BRACKET = re.compile(r"\[([^\[\]]{1,%d})\]\s*$" % MAX_LEN)
_PAREN = re.compile(r"\(([^()]{1,%d})\)\s*$" % MAX_LEN)


def from_label(label: str) -> str:
    """Einheit aus einer Bezeichnung wie „AC-Leistung [W]“ oder „Ladeleistung (W)“ lesen.

    Eckige Klammern am Ende gelten immer als Einheit, runde nur bei bekannten Einheiten
    (sonst wäre z. B. „Zustand (307 = Ok)“ eine Einheit)."""
    label = str(label or "")
    m = _BRACKET.search(label)
    if m:
        u = safe(m.group(1).strip())
        return {"m3": "m³", "m3/h": "m³/h"}.get(u, u)
    m = _PAREN.search(label)
    if m and m.group(1).strip().lower() in _KNOWN:
        u = _KNOWN[m.group(1).strip().lower()]
        return {"m3": "m³", "m3/h": "m³/h"}.get(u, u)
    return ""


def fill(items: list[dict]) -> list[dict]:
    """Browse-Ergebnis: fehlende Einheiten aus der Bezeichnung ergänzen (Plugins dürfen „unit“ selbst setzen)."""
    for it in items or []:
        if not isinstance(it, dict):
            continue
        u = safe(it.get("unit")) if it.get("unit") else from_label(it.get("label", ""))
        if not u and isinstance(it.get("meter"), dict):
            u = safe(it["meter"].get("unit"))
        if u:
            it["unit"] = u
        else:
            it.pop("unit", None)
    return items
