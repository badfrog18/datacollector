#!/usr/bin/env python3
"""Erzeugt die Einstellungs-Tabellen im Wiki (docs/de, docs/en) direkt aus dem Programm.

In den Wiki-Seiten stehen Blöcke wie
    <!-- AUTO:conn:modbus_tcp -->  ...  <!-- /AUTO -->
    <!-- AUTO:target:influxdb -->  ...  <!-- /AUTO -->
Deren Inhalt wird bei jedem Lauf neu geschrieben (Deutsch aus dem Code, Englisch über
app/static/lang/en.json). So stimmen Feldnamen, Standardwerte und Hilfetexte immer mit der
Oberfläche überein.

    python tools/gen_docs.py          # Blöcke aktualisieren
    python tools/gen_docs.py --check  # nur prüfen (Exit 1, wenn etwas veraltet ist)
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import i18n                          # noqa: E402
from app.plugins import REGISTRY, load_plugins  # noqa: E402
from app.targets import TARGET_TYPES          # noqa: E402

BLOCK = re.compile(r"(<!-- AUTO:(conn|target):([a-z0-9_]+) -->\n)(.*?)(<!-- /AUTO -->)", re.S)
H = {
    "de": {"field": "Feld", "def": "Standard", "help": "Hinweis", "conn": "Einstellungen der Verbindung",
           "var": "Einstellungen je Variable", "target": "Einstellungen der Datenbank", "opts": "Auswahl",
           "req": "Pflichtfeld", "browse": "**Variablen suchen** wird unterstützt.", "secret": "wird nie angezeigt oder exportiert"},
    "en": {"field": "Field", "def": "Default", "help": "Notes", "conn": "Connection settings",
           "var": "Settings per variable", "target": "Database settings", "opts": "Options",
           "req": "required", "browse": "**Search variables** is supported.", "secret": "never shown or exported"},
}


def t(text, lang):
    """Text übersetzen, Deutsch bleibt wie er ist."""
    return i18n.tr(text, lang) if lang != "de" and text else text


def cell(s):
    """Text für eine Markdown-Tabelle: Trennstriche maskieren, einzeilig."""
    return str(s).replace("|", "\\|").replace("\n", " ").strip()


def table(fields, lang):
    """Tabelle der Einstellungen aus den Feldern eines Plugins oder Ziels."""
    h = H[lang]
    rows = [f"| {h['field']} | {h['def']} | {h['help']} |", "|---|---|---|"]
    for f in fields:
        name = t(f.label, lang) + (f" ({h['req']})" if f.required else "")
        default = "" if f.default in (None, "") else f"`{t(str(f.default), lang)}`"
        notes = [t(f.help, lang)] if f.help else []
        if f.options:
            notes.append(f"{h['opts']}: " + ", ".join(f"`{t(o, lang)}`" for o in f.options))
        if f.type == "password":
            notes.append(f"🔒 {h['secret']}")
        rows.append(f"| {cell(name)} | {cell(default)} | {cell(' · '.join(n for n in notes if n))} |")
    return "\n".join(rows)


def render(kind, key, lang):
    """Inhalt eines Blocks: Verbindung (conn) oder Schreibziel."""
    h = H[lang]
    if kind == "conn":
        p = REGISTRY.get(key)
        if not p:
            return f"*(unbekannter Typ {key})*\n"
        out = [f"**{t(p.label, lang)}** – {t(p.description, lang)}", ""]
        if p.supports_browse:
            out += [h["browse"], ""]
        if p.connection_fields:
            out += [f"*{h['conn']}*", "", table(p.connection_fields, lang), ""]
        if p.variable_fields:
            out += [f"*{h['var']}*", "", table(p.variable_fields, lang), ""]
        return "\n".join(out)
    tt = TARGET_TYPES.get(key)
    if not tt:
        return f"*(unbekannter Typ {key})*\n"
    return "\n".join([f"**{t(tt.label, lang)}** – {t(tt.description, lang)}", "", f"*{h['target']}*", "",
                      table(tt.fields, lang), ""])


def main(check=False):
    """Alle Wiki-Seiten durchgehen; mit check nur melden, was veraltet ist."""
    load_plugins()
    stale = []
    for lang in ("de", "en"):
        for md in sorted((ROOT / "docs" / lang).rglob("*.md")):
            src = md.read_text(encoding="utf-8")
            new = BLOCK.sub(lambda m: m.group(1) + render(m.group(2), m.group(3), lang) + m.group(5), src)
            if new != src:
                stale.append(str(md.relative_to(ROOT)))
                if not check:
                    md.write_text(new, encoding="utf-8")
    print(("veraltet: " if check else "aktualisiert: ") + (", ".join(stale) or "nichts"))
    return 1 if check and stale else 0


if __name__ == "__main__":
    sys.exit(main("--check" in sys.argv))
