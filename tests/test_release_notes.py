import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import release_notes  # noqa: E402

CL = """# Changelog

## [Unreleased]

## [1.2.0] – 2027-01-01

### Neu
- Etwas

## [1.1.0] – 2026-12-01
- Alt
"""


def test_abschnitt():
    assert release_notes.changelog_section(CL, "1.2.0") == "### Neu\n- Etwas"
    assert release_notes.changelog_section(CL, "1.1.0") == "- Alt"
    assert release_notes.changelog_section(CL, "9.9.9") == ""


def test_build(tmp_path):
    (tmp_path / "CHANGELOG.md").write_text(CL, encoding="utf-8")
    out = release_notes.build("1.2.0", "x", str(tmp_path))
    assert out.startswith("Windows-Programm") and "ghcr.io/x/" in out and "- Etwas" in out
    assert release_notes.build("3.0.0", "x", str(tmp_path)).count("\n") == 2
    d = tmp_path / ".github" / "release-notes"
    d.mkdir(parents=True)
    (d / "v1.2.0.md").write_text("# Hand\n", encoding="utf-8")
    out = release_notes.build("1.2.0", "x", str(tmp_path))
    assert "# Hand" in out and "- Etwas" not in out


def test_echtes_repo():
    out = release_notes.build("0.23.0")
    assert "Formel-Variablen" in out and "## English" in out
