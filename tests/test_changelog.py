from app import updates


def test_changelog_section(tmp_path, monkeypatch):
    (tmp_path / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [Unreleased]\n- neu\n\n## [1.2.0] – 2026-12-22\n### Neu\n- **A** `x`\n\n## [1.1.0]\n- alt\n",
        encoding="utf-8")
    monkeypatch.setattr(updates, "_changelog_path", lambda: str(tmp_path / "CHANGELOG.md"))
    monkeypatch.setattr(updates, "_changelog", None)
    monkeypatch.setattr(updates, "_version", "1.2.0")
    c = updates.changelog()
    assert c["version"] == "1.2.0"
    assert c["notes"] == "### Neu\n- **A** `x`"
    assert c["url"].startswith("https://github.com/")


def test_changelog_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "_changelog_path", lambda: str(tmp_path / "fehlt.md"))
    monkeypatch.setattr(updates, "_changelog", None)
    monkeypatch.setattr(updates, "_version", "9.9.9")
    assert updates.changelog()["notes"] == ""


def test_shipped_changelog_has_current_version(monkeypatch):
    from app.main import VERSION
    monkeypatch.setattr(updates, "_changelog", None)
    monkeypatch.setattr(updates, "_version", VERSION)
    assert updates.changelog()["notes"]
