"""Jede mitgelieferte Bibliothek braucht ihren Lizenztext und eine Zeile in THIRD_PARTY.md."""
import re
from importlib import metadata
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from packaging.requirements import Requirement

from app import auth, licenses, store

ROOT = Path(__file__).resolve().parent.parent


def _closure() -> set[str]:
    """Pakete aus requirements.txt samt allen Unterpaketen, wie sie hier installiert sind."""
    todo = [Requirement(x) for x in (ROOT / "requirements.txt").read_text().split("\n") if x.strip()]
    seen: dict[str, set[str]] = {}
    while todo:
        r = todo.pop()
        name = licenses.norm(r.name)
        extras = set(r.extras) | {""}
        if extras <= seen.get(name, set()):
            continue
        seen.setdefault(name, set()).update(extras)
        try:
            requires = metadata.requires(r.name) or []
        except metadata.PackageNotFoundError:
            continue
        for x in map(Requirement, requires):
            if x.marker is None or any(x.marker.evaluate({"extra": e}) for e in seen[name]):
                todo.append(x)
    return set(seen)


def test_every_package_has_text():
    need = _closure()
    got = {licenses.norm(p["name"]): p for p in licenses.packages()}
    assert len(need) > 60
    assert not [n for n in sorted(need) if n in got and not got[n]["texts"]]


def test_third_party_list_is_complete():
    doc = (ROOT / "THIRD_PARTY.md").read_text(encoding="utf-8")
    listed = {licenses.norm(w) for w in re.findall(r"[A-Za-z0-9][\w.-]*\w", doc)}
    assert not sorted(_closure() - listed)


def test_collect():
    text, _ = licenses.collect()
    for part in ("Copyright (c) 2026 badfrog18", "GNU GENERAL PUBLIC LICENSE", "GNU LESSER GENERAL PUBLIC LICENSE",
                 "Kazuhiko Arase", "FreeTDS", "Chris Liechti"):
        assert part in text
    assert "WebView2" not in text or any(licenses.norm(p["name"]) == "pywebview" for p in licenses.packages())


def test_files_exist():
    used = {f for *_, files in licenses.EXTRA for f in files}
    assert not [f for f in used if not (licenses.APP / f).is_file()]
    used |= {f"license_texts/{f}" for f in licenses.MISSING.values()} | {"license_texts/Datencollector.txt"}
    assert {f"license_texts/{p.name}" for p in licenses.TEXTS.iterdir()} <= used      # nichts liegt ungenutzt herum
    assert licenses.OWN_LICENSE.read_text() == (ROOT / "LICENSE").read_text()
    assert (ROOT / "LICENSE").read_text() in (ROOT / "android/app/src/main/assets/licenses.txt").read_text()


def test_exe_reads_bundled_file(tmp_path, monkeypatch):
    (tmp_path / licenses.FILE_NAME).write_text("Lizenzen für Windows", encoding="utf-8")
    monkeypatch.setattr(licenses.sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(licenses, "_text", None)
    assert licenses.text() == "Lizenzen für Windows"
    monkeypatch.setattr(licenses, "_text", None)


@pytest.mark.parametrize("latin", [b"Gr\xfc\xdfe\r\n", "\ufeffGrüße\n".encode()])
def test_read_encodings(tmp_path, latin):
    p = tmp_path / "LICENSE"
    p.write_bytes(latin)
    assert licenses._read(p) == "Grüße"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    auth._FAILS.clear()
    yield
    if store._db is not None:
        store._db.close()
    store._db = None


@pytest.mark.parametrize("role,code", [("admin", 200), ("bearbeiter", 200), ("betrachter", 403), (None, 401)])
def test_endpoint(db, role, code):
    from app import main
    auth.create_user({"username": "chef", "pw_hash": "", "role": "admin"})
    if role:
        uid = auth.create_user({"username": "test", "pw_hash": "", "role": role})
    c = TestClient(main.app, cookies={"dc_session": auth.new_session(uid)} if role else {}, headers={"X-DC": "1"})
    r = c.get("/api/licenses")
    assert r.status_code == code
    if code == 200:
        assert r.headers["content-type"].startswith("text/plain") and "FreeTDS" in r.text
