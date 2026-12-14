"""Beschreibung des GitHub-Releases erzeugen (aufgerufen vom Windows-Build).

    python tools/release_notes.py 0.23.0 dist/RELEASE_NOTES.md

Inhalt: Download-Hinweis, dann
  * .github/release-notes/v<Version>.md, falls vorhanden (handgeschriebene Notes DE/EN), sonst
  * der Abschnitt „## [<Version>]“ aus CHANGELOG.md.
So bleibt die Beschreibung erhalten, wenn ein weiterer Push auf main das Release derselben Version neu schreibt.
"""
from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD = ("Windows-Programm: `Datencollector.exe` herunterladen und starten.\n"
        "Docker/Unraid: `ghcr.io/{owner}/datacollector:latest`\n")


def changelog_section(text: str, version: str) -> str:
    """Abschnitt einer Version ohne Überschrift; leer, wenn es ihn nicht gibt."""
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.S | re.M)
    return m.group(1).strip() if m else ""


def build(version: str, owner: str = "badfrog18", root: str = ROOT) -> str:
    notes = ""
    p = os.path.join(root, ".github", "release-notes", f"v{version}.md")
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            notes = f.read().strip()
    else:
        cl = os.path.join(root, "CHANGELOG.md")
        if os.path.isfile(cl):
            with open(cl, encoding="utf-8") as f:
                notes = changelog_section(f.read(), version)
            if notes:
                notes = "## Änderungen / Changes\n\n" + notes
    out = HEAD.format(owner=owner)
    return out + ("\n" + notes + "\n" if notes else "")


def main(argv):
    if len(argv) != 3 or not re.fullmatch(r"\d+\.\d+\.\d+", argv[1]):
        print("Aufruf: release_notes.py <X.Y.Z> <Ausgabedatei>", file=sys.stderr)
        return 2
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER", "badfrog18")
    with open(argv[2], "w", encoding="utf-8") as f:
        f.write(build(argv[1], owner))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
