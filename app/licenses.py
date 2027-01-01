"""Lizenztexte der mitgelieferten Bibliotheken in einem Text sammeln.

MIT, BSD, Apache und LGPL verlangen, dass ihr Text bei der Weitergabe dabei ist. Die Texte kommen aus den
installierten Paketen selbst (dist-info), damit sie nach jedem Update von allein stimmen. Was dort fehlt, liegt in
app/license_texts und steht unten in EXTRA.

- Docker, Linux, Python: wird beim ersten Abruf aus der laufenden Umgebung gesammelt.
- Windows-EXE: PyInstaller übernimmt die Lizenzdateien nicht, deshalb schreibt windows/build.ps1 sie vorher mit
  „python -m app.licenses <Datei>“ in eine Datei, die ins Paket kommt und auch beim Release liegt.

Nur Standardbibliothek, weil das Modul beim Bauen allein läuft.
"""
from __future__ import annotations

import hashlib
import re
import sys
import sysconfig
import threading
from importlib import metadata
from pathlib import Path

FILE_NAME = "Datencollector-Lizenzen.txt"
APP = Path(__file__).resolve().parent
TEXTS = APP / "license_texts"
_IS_TEXT = re.compile(r"(licen[cs]e|copying|notice|authors|copyright)", re.I)
_NO_TEXT = re.compile(r"\.(py|pyc|pyi|js|json|html)$", re.I)   # z. B. packaging/licenses/__init__.py

# Pakete ohne eigenen Lizenztext: Name (normalisiert) -> Datei in license_texts
MISSING = {"bacpypes3": "bacpypes3.txt", "proxy-tools": "proxy_tools.txt", "pyserial": "pyserial.txt"}

# Teile, die kein eigenes Python-Paket sind: (Name, Lizenz, nur mit diesem Paket, nur auf, Dateien).
# "Nur mit Paket" hält z. B. WebView2 aus dem Docker-Image heraus.
EXTRA = [
    ("DejaVu Sans Condensed", "Bitstream Vera", None, None, ["fonts/LICENSE-DejaVu.txt"]),
    ("uPlot", "MIT", None, None, ["static/uPlot.LICENSE"]),
    ("qrcode-generator", "MIT", None, None, ["license_texts/qrcode-generator.txt"]),
    ("Swagger UI", "Apache-2.0", None, None,
     ["static/swagger/LICENSE", "static/swagger/NOTICE", "static/swagger/swagger-ui-bundle.js.LICENSE.txt"]),
    ("FreeTDS (in pymssql)", "LGPL-2.0-or-later", "pymssql", None, ["license_texts/LGPL-2.txt"]),
    ("libpq (in psycopg-binary)", "PostgreSQL", "psycopg-binary", None, ["license_texts/PostgreSQL.txt"]),
    ("OpenSSL 3 und neuer (in cryptography, psycopg-binary, pymssql)", "Apache-2.0", "cryptography", None,
     ["license_texts/Apache-2.0.txt"]),
    ("OpenSSL 1.1 (in pymssql)", "OpenSSL und SSLeay", "pymssql", "linux", ["license_texts/OpenSSL-1.1.txt"]),
    ("MIT Kerberos, libcom_err (in psycopg-binary, pymssql)", "MIT", "psycopg-binary", "linux", ["license_texts/Kerberos.txt"]),
    ("OpenLDAP (in psycopg-binary)", "OLDAP-2.8", "psycopg-binary", "linux", ["license_texts/OpenLDAP.txt"]),
    ("Cyrus SASL (in psycopg-binary)", "BSD mit Nennung (CMU)", "psycopg-binary", "linux", ["license_texts/Cyrus-SASL.txt"]),
    ("keyutils (in psycopg-binary, pymssql)", "LGPL-2.0-or-later", "psycopg-binary", "linux", ["license_texts/LGPL-2.txt"]),
    ("PCRE2 (in pymssql)", "BSD-3-Clause", "pymssql", "linux", ["license_texts/PCRE2.txt"]),
    ("Microsoft WebView2 (in pywebview)", "BSD-3-Clause", "pywebview", "win32", ["license_texts/WebView2.txt"]),
    # Die LGPL 3 ergänzt die GPL 3 nur und verlangt deshalb beide Texte; die meisten Pakete legen nur die LGPL bei.
    ("GNU General Public License 3 (Grundlage der LGPL 3)", "gilt für die LGPL-3.0-Bibliotheken oben", None, None,
     ["license_texts/GPL-3.txt"]),
]

INTRO = """Datencollector: Lizenzen der enthaltenen Bibliotheken
Datencollector: licenses of the bundled libraries

Der Datencollector steht unter der MIT-Lizenz (erster Abschnitt). Die Bibliotheken stehen unter ihrer jeweils
eigenen Lizenz und sind unverändert enthalten. Quelltext und Bauanleitung:
Datencollector itself is MIT licensed (first section). The libraries are included unmodified, each under its own
license. Source code and build script:
https://github.com/badfrog18/datacollector
"""

# Der Text der eigenen Lizenz steht hier, weil LICENSE im Wurzelordner nicht überall mitkommt (Docker, Linux).
OWN_LICENSE = TEXTS / "Datencollector.txt"


def norm(name: str) -> str:
    """Paketname wie auf PyPI verglichen (PyYAML = pyyaml, mcp_types = mcp-types)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _read(p: Path) -> str:
    """Textdatei lesen; alte Pakete nutzen teils noch Latin-1."""
    raw = p.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    return text.replace("\r\n", "\n").strip("\n")


def license_name(md) -> str:
    """Kurzname der Lizenz aus den Paketdaten. Im alten Feld License steht manchmal der ganze Text."""
    if md.get("License-Expression"):
        return md["License-Expression"]
    first = (md.get("License") or "").strip().split("\n")[0]
    if first and len(first) <= 80:
        return first
    cl = [c.split("::")[-1].strip() for c in md.get_all("Classifier") or [] if c.startswith("License ::")]
    return ", ".join(cl) or "siehe Text"


def _homepage(md) -> str:
    """Adresse des Projekts; bei LGPL der Weg zum Quelltext."""
    return f"https://pypi.org/project/{md['Name']}/"


def packages() -> list[dict]:
    """Installierte Pakete mit Version, Lizenz und Lizenztexten, nach Namen sortiert."""
    out = {}
    for d in metadata.distributions():
        name = d.metadata["Name"]
        if not name or norm(name) in out:      # erster Treffer im Suchpfad ist der, der importiert wird
            continue
        texts = []
        for f in d.files or []:
            if _IS_TEXT.search(f.name) and not _NO_TEXT.search(f.name):
                try:
                    texts.append((str(f), _read(Path(d.locate_file(f)))))
                except OSError:
                    continue
        extra = MISSING.get(norm(name))
        if not texts and extra:
            texts.append((extra, _read(TEXTS / extra)))
        out[norm(name)] = {"name": name, "version": d.version, "license": license_name(d.metadata),
                           "url": _homepage(d.metadata), "texts": texts}
    return [out[k] for k in sorted(out)]


def _python_license() -> str:
    """Lizenz von Python selbst (die EXE enthält es). Unter Debian/Ubuntu liegt sie nicht beim Python, dort wird
    Python auch nicht von uns weitergegeben."""
    for p in (Path(sys.base_prefix) / "LICENSE.txt", Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"):
        if p.is_file():
            return _read(p)
    return ""


def collect() -> tuple[str, list[str]]:
    """Gesamttext und die Namen der Pakete ohne Lizenztext."""
    pkgs = packages()
    names = {norm(p["name"]) for p in pkgs}
    seen: dict[str, str] = {}      # gleicher Text (z. B. LGPL) nur einmal, danach Verweis
    parts, missing = [INTRO], []

    def section(title: str, lic: str, url: str, texts: list[tuple[str, str]]):
        """Abschnitt für eine Bibliothek anhängen."""
        parts.append("\n".join(x for x in ("=" * 100, title, f"Lizenz / License: {lic}", url, "=" * 100) if x) + "\n")
        for _, text in texts:
            key = hashlib.sha256(" ".join(text.split()).encode()).hexdigest()
            if key in seen and len(text) > 3000:
                parts.append(f"(Gleicher Text wie bei / same text as: {seen[key]})\n")
            else:
                seen.setdefault(key, title)
                parts.append(text + "\n")

    section("Datencollector", "MIT", "", [("", _read(OWN_LICENSE))])
    py = _python_license()
    if py:
        section(f"Python {sys.version.split()[0]}", "PSF-2.0", "https://www.python.org/", [("", py)])
    for p in pkgs:
        if not p["texts"]:
            missing.append(p["name"])
        section(f"{p['name']} {p['version']}", p["license"], p["url"],
                p["texts"] or [("", "(Das Paket enthält keinen Lizenztext / no license text in the package)")])
    for title, lic, needs, platform, files in EXTRA:
        if (needs is None or needs in names) and (platform is None or sys.platform == platform):
            section(title, lic, "", [(f, _read(APP / f)) for f in files])
    return "\n".join(parts), missing


_text: str | None = None
_lock = threading.Lock()


def text() -> str:
    """Lizenztexte für das Info-Fenster. Ändern sich nur mit einem Update, deshalb nur einmal gesammelt."""
    global _text
    with _lock:
        if _text is None:
            base = getattr(sys, "_MEIPASS", None)      # nur in der EXE gesetzt
            _text = (Path(base) / FILE_NAME).read_text(encoding="utf-8") if base else collect()[0]
        return _text


def main(argv: list[str]) -> int:
    """Datei für die Windows-EXE schreiben."""
    if len(argv) != 2:
        print(f"Aufruf: python -m app.licenses <Zieldatei, z. B. dist/{FILE_NAME}>", file=sys.stderr)
        return 2
    content, missing = collect()
    dst = Path(argv[1])
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(content, encoding="utf-8")
    print(f"{dst}: {len(content) // 1024} KB")
    # Kein Abbruch: Ein Update ohne Lizenzdatei soll kein Release verhindern. GitHub zeigt die Zeile als Warnung.
    for name in missing:
        print(f"::warning::Lizenztext fehlt für {name}: in app/license_texts ablegen und in app/licenses.py (MISSING) eintragen")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
