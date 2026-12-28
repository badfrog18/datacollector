"""Dauerhaftes Log (app/eventlog.py): Zusammenfassen, Ende, Neustart, Collector-Anbindung, REST-API und Rechte."""
import logging
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import apitokens, auth, collector, diag, eventlog, store  # noqa: E402

LOG = eventlog.LOG


@pytest.fixture()
def elog(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    auth._FAILS.clear()
    LOG.start("1.2.3")
    yield LOG
    LOG.stop()
    if store._db is not None:
        store._db.close()
    store._db = None


def entries(**kw):
    return [e for e in LOG.query(**kw)["entries"] if e["level"] != "info"]


def test_repeat_is_one_entry_and_ends(elog):
    for _ in range(5):
        elog.problem("verbindung", 1, "KNX", "falscher DPT", level="warn", vid=7, variable="Licht")
    e, = entries()
    assert (e["count"], e["ended"], e["variable"], e["source"]) == (5, None, "Licht", "KNX")
    elog.resolved("verbindung", 1, 8)        # andere Variable
    assert entries(active=True)
    elog.resolved("verbindung", 1, 7)
    assert entries()[0]["ended"] and not entries(active=True)
    # Wackelkontakt: kurz danach wieder da -> selber Eintrag, wieder offen
    elog.problem("verbindung", 1, "KNX", "falscher DPT", level="warn", vid=7, variable="Licht")
    e, = entries()
    assert e["count"] == 6 and e["ended"] is None


def test_changing_device_text_does_not_flood(elog, monkeypatch):
    # Der gelesene Wert in Anführungszeichen zählt nicht: ein Eintrag
    for x in ("abc", "xyz"):
        elog.problem("verbindung", 1, "MQTT", f"Keine Zahl: '{x}'", level="warn", vid=1, variable="A")
    assert [(e["msg"], e["count"]) for e in entries()] == [("Keine Zahl: 'xyz'", 2)]
    elog.resolved("verbindung", 1, 1)
    # ganz andere Texte: höchstens MAX_NEW neue Einträge, danach zählt der letzte weiter
    for i in range(500):
        elog.problem("verbindung", 1, "HTTP", "Fehler " + "".join(chr(97 + int(d)) for d in str(i)), vid=2, variable="B")
    es = entries(variable="B")
    assert len(es) == eventlog.MAX_NEW["verbindung"] and sum(e["count"] for e in es) == 500
    assert es[0]["msg"] == "Fehler ejj" and len(entries(variable="B", active=True)) == 1
    elog.resolved("verbindung", 1, 2)
    assert not entries(active=True)
    # nach MERGE_S wieder neue Einträge, der Speicher ist dann leer
    now = time.time()
    monkeypatch.setattr(eventlog.time, "time", lambda: now + eventlog.MERGE_S + 5)
    elog.flush()
    assert not elog.rate and not elog.recent
    elog.problem("verbindung", 1, "HTTP", "neu", vid=2, variable="B")
    assert len(entries(variable="B")) == eventlog.MAX_NEW["verbindung"] + 1


def test_new_message_closes_old_and_numbers_do_not_count(elog):
    elog.problem("datenbank", 1, "PG", "Timeout nach 5 s")
    elog.problem("datenbank", 1, "PG", "Timeout nach 7 s")
    assert [(e["msg"], e["count"]) for e in entries()] == [("Timeout nach 7 s", 2)]
    elog.problem("datenbank", 1, "PG", "Anmeldung abgelehnt")
    assert len(entries()) == 2 and [e["msg"] for e in entries(active=True)] == ["Anmeldung abgelehnt"]


def test_slow_interval_continues_but_old_problem_starts_anew(elog, monkeypatch):
    t = [time.time()]
    monkeypatch.setattr(eventlog.time, "time", lambda: t[0])
    elog.problem("verbindung", 1, "A", "x", vid=1)
    t[0] += 3600                              # Abfrage nur stündlich: besteht weiter
    elog.problem("verbindung", 1, "A", "x", vid=1)
    assert entries()[0]["count"] == 2
    elog.resolved("verbindung", 1, 1)
    t[0] += eventlog.MERGE_S + 1
    elog.problem("verbindung", 1, "A", "x", vid=1)
    assert [e["count"] for e in entries()] == [1, 2]


def test_survives_restart_and_crash(elog):
    elog.problem("verbindung", 1, "SPS", "weg")
    elog.stop()
    elog.start("1.2.3")
    e, = entries()
    assert e["ended"] == e["last"]
    elog.problem("verbindung", 1, "SPS", "hart abgebrochen")
    elog.flush()
    elog.db.close()                           # ohne stop(): Eintrag steht noch offen in der Datei
    elog._stop.set()
    elog.db = None
    elog.start("1.2.3")
    assert len(entries()) == 2 and not entries(active=True)
    if os.name == "posix":
        assert os.stat(elog.path()).st_mode & 0o077 == 0


def test_damaged_file_starts_new(elog):
    p = elog.path()
    elog.stop()
    with open(p, "wb") as f:
        f.write(b"kaputt" * 1000)
    elog.start("1")
    elog.problem("verbindung", 1, "SPS", "x")
    assert len(entries()) == 1 and os.path.exists(p + ".defekt")


def test_write_error_keeps_entries(elog, monkeypatch):
    real = elog.db
    elog.problem("verbindung", 1, "SPS", "x")

    class Full:
        def execute(self, *a):
            raise eventlog.sqlite3.OperationalError("database or disk is full")

        def rollback(self):
            pass
    with elog.db_lock:
        elog.db = Full()
        elog.flush()
        elog.db = real
    assert len(entries(kind="verbindung")) == 1


def test_prune(elog, monkeypatch):
    monkeypatch.setitem(eventlog.KEEP_DEFAULT, "max_entries", 10)
    now = time.time()
    for i in range(15):
        elog.event("programm", None, "m", f"Meldung {i}")
    elog.event("datenbank", 1, "PG", "alt")
    elog.flush()
    elog.db.execute("UPDATE log SET last=? WHERE msg='alt'", (now - 91 * 86400,))
    elog.prune()
    assert not entries(kind="datenbank") and [e["msg"] for e in entries()][-1] == "Meldung 5"


def test_search_escapes_wildcards(elog):
    elog.event("programm", None, "m", "100% voll")
    elog.event("programm", None, "m", "100 voll")
    assert [e["msg"] for e in entries(q="0%")] == ["100% voll"]


def test_python_warnings_without_secrets_and_duplicates(elog):
    diag.install_log_handler()
    lg = logging.getLogger("app.test")
    lg.warning("http://x/?password=geheim")
    lg.warning("ERSTEINRICHTUNG: Einrichtungscode ABC")
    lg.warning("[SPS] Verbindungsfehler", extra=diag.IN_LOG)
    logging.getLogger("pymodbus.logging").error("Repeating....")
    e, = entries()
    assert "geheim" not in e["msg"] and e["source"] == "app.test"


class FakePlugin:
    """Liefert vorgegebene Ergebnisse je Variable."""
    res: dict = {}

    def read(self, vs):
        return {v["id"]: self.res[v["name"]] for v in vs}


def test_collector_cycle(elog, monkeypatch):
    cid = store.create_connection({"name": "KNX", "type": "simulator", "enabled": False, "interval_s": 0.1,
                                   "measurement": "", "tags": {}, "params": {}})
    for n in ("a", "b"):
        store.create_variable(cid, {"name": n, "params": {}})
    monkeypatch.setattr(collector.targets, "dispatch", lambda *a: None)
    w = collector.Worker(store.get_connection(cid))
    w.plugin = FakePlugin()

    def cycle(**res):
        w.plugin.res = res
        w.due.clear()
        w._cycle()
    cycle(a=1, b=ValueError("DPT 5.001"))
    assert [(e["variable"], e["msg"], e["level"]) for e in entries(active=True)] == [("b", "DPT 5.001", "warn")]
    cycle(a=1, b=2)
    assert not entries(active=True)
    # Alle weg: ein Fehler der Verbindung (kommt aus _run), keine Zeile je Variable
    with pytest.raises(RuntimeError):
        cycle(a=ConnectionError("weg"), b=ConnectionError("weg"))
    assert len(entries()) == 1
    # Nach dem Stoppen meldet der auslaufende Thread nichts mehr
    w.stop()
    cycle(a=1, b=ValueError("anders"))
    assert len(entries()) == 1


def test_api_and_rights(elog):
    from fastapi.testclient import TestClient
    from app import main
    h = {}
    for name, role in (("er", "admin"), ("be", "bearbeiter"), ("vi", "betrachter")):
        uid = auth.create_user({"username": name, "pw_hash": auth.hash_pw("geheim123"), "role": role})
        h[name] = {"Authorization": "Bearer " + apitokens.create(uid, name, "read", 30)[0]}
    cid = store.create_connection({"name": "SPS", "type": "simulator", "enabled": False, "interval_s": 1,
                                   "measurement": "", "tags": {}, "params": {}})
    elog.problem("verbindung", cid, "SPS", "Adresse falsch", level="warn", vid=3, variable="Druck")
    elog.event("datenbank", 1, "PG", "5 Datensätze verworfen", level="error")
    c = TestClient(main.app)     # ohne lifespan: Log läuft schon
    for url in ("/api/log", "/api/v1/log"):
        assert c.get(url).status_code == 401
        assert c.get(url, headers=h["vi"]).status_code == 403
        assert c.get(url, headers=h["be"]).status_code == 200

    def v1(**p):
        return c.get("/api/v1/log", headers=h["be"], params=p)
    r = v1(connection="SPS", active=True).json()
    e = r["entries"][0]
    assert r["total"] == 1 and (e["kind"], e["level"], e["variable"], e["end"]) == ("connection", "warning", "Druck", None)
    assert v1(kind="database").json()["entries"][0]["variable"] is None
    assert v1(level="error").json()["total"] == 1 and v1(search="druck").json()["total"] == 1
    assert v1(end="-1h").json()["total"] == 0 and v1(start="-1h", limit=1).json()["total"] == 3
    assert v1(kind="x").status_code == 422 and v1(connection="gibtsnicht").status_code == 404
    assert v1(start="quatsch").status_code == 400
    r = c.get("/api/log", headers=h["be"], params={"kind": "verbindung", "source_id": cid, "q": "falsch"}).json()
    assert r["total"] == 1 and r["entries"][0]["msg"] == "Adresse falsch"
    assert c.get("/api/log", headers=h["be"], params={"kind": "'"}).status_code == 422


def test_export(elog):
    from xml.etree import ElementTree as ET
    from fastapi.testclient import TestClient
    from app import main
    h = {}
    for name, role in (("be", "bearbeiter"), ("vi", "betrachter")):
        uid = auth.create_user({"username": name, "pw_hash": auth.hash_pw("geheim123"), "role": role})
        h[name] = {"Authorization": "Bearer " + apitokens.create(uid, name, "read", 30)[0]}
    elog.problem("verbindung", 1, "Halle <1> & Büro", "Zeile 1\nZeile 2 \x00\x1b \ufffe </message>", level="warn", vid=3, variable="Druck")
    elog.event("datenbank", 1, "PG", "voll", level="error")
    c = TestClient(main.app)

    def get(user="be", **p):
        return c.get("/api/log/export", headers=h[user], params=p)
    assert get("vi", format="xml").status_code == 403 and c.get("/api/log/export?format=xml").status_code == 401
    assert get(format="csv").status_code == 422 and get().status_code == 422
    r = get(format="xml", tz="Europe/Vienna")
    assert 'filename="datencollector-log-' in r.headers["content-disposition"] and r.headers["content-type"] == "application/xml"
    es = {e.findtext("kind"): e for e in ET.fromstring(r.content)}
    e = es["connection"]
    assert e.findtext("source") == "Halle <1> & Büro" and "</message>" in e.findtext("message")
    assert e.find("end") is None and es["database"].find("end") is not None and es["database"].find("variable") is None
    assert e.findtext("start")[-6:] in ("+01:00", "+02:00")
    # Text: eine Zeile je Eintrag, Filter wirkt, Sprache wählbar
    t = get(format="txt", kind="verbindung", tz="kein/../Name", lang="en").content.decode("utf-8-sig")
    lines = t.strip().split("\r\n")
    assert len(lines) == 4 and lines[2].startswith("Start") and "active" in lines[3] and "Warning" in lines[3]
    assert "Zeile 1 Zeile 2" in lines[3] and "PG" not in t
    # Filter ohne Treffer: gültige, leere Datei
    assert len(ET.fromstring(get(format="xml", q="gibtsnicht").content)) == 0


def test_export_in_pages(elog, monkeypatch):
    """Mehrere Seiten: nichts fehlt oder doppelt, neue Einträge während des Exports stören nicht, Sperre frei."""
    from xml.etree import ElementTree as ET
    monkeypatch.setattr(eventlog.logexport, "PAGE", 7)
    monkeypatch.setitem(eventlog.MAX_NEW, "programm", 100)
    for i in range(50):
        elog.event("programm", None, "m", f"Meldung {i}")
    for fmt in ("xml", "txt"):
        parts = eventlog.export(fmt, "1", q="Meldung")
        elog.event("programm", None, "m", f"Meldung neu {fmt}")
        data = b"".join(parts)
        assert data.count(b"Meldung ") == 50 + (fmt == "txt")   # samt „neu xml“ vom ersten Durchlauf
        if fmt == "xml":
            root = ET.fromstring(data)
            assert root.get("count") == "50" and [e.findtext("message") for e in root] == [f"Meldung {i}" for i in range(49, -1, -1)]
        else:
            lines = data.decode("utf-8-sig").split("\r\n")
            assert len({x.index("Meldung") for x in lines[2:-1]}) == 1 and "neu txt" not in data.decode()   # Spalten ausgerichtet


def test_audit_export(elog):
    from xml.etree import ElementTree as ET
    from fastapi.testclient import TestClient
    from app import main
    h = {}
    for name, role in (("er", "admin"), ("be", "bearbeiter"), ("vi", "betrachter")):
        uid = auth.create_user({"username": name, "pw_hash": auth.hash_pw("geheim123"), "role": role})
        h[name] = {"Authorization": "Bearer " + apitokens.create(uid, name, "read", 30)[0]}
    auth.audit("Büro & <Co>", "Bericht gelöscht", "DELETE /api/reports/1")
    for _ in range(350):                       # mehr als die Oberfläche anzeigt
        auth.audit("er", "Anmeldung", "1.2.3.4")
    c = TestClient(main.app)
    url = "/api/audit/export?format="
    assert c.get(url + "xml").status_code == 401
    assert c.get(url + "xml", headers=h["be"]).status_code == 403 and c.get(url + "xml", headers=h["vi"]).status_code == 403
    assert c.get(url + "csv", headers=h["er"]).status_code == 422
    r = c.get(url + "xml", headers=h["er"])
    root = ET.fromstring(r.content)
    assert "datencollector-aenderungen-" in r.headers["content-disposition"] and root.tag == "audit" and len(root) == 351
    assert root[-1].findtext("user") == "Büro & <Co>" and root[-1].findtext("detail") == "DELETE /api/reports/1"
    t = c.get(url + "txt&lang=en", headers=h["er"]).content.decode("utf-8-sig").strip().split("\r\n")
    assert len(t) == 354 and "Audit log" in t[0] and "Report deleted" in t[-1]


def test_keep_settings(elog):
    from fastapi.testclient import TestClient
    from app import main
    h = {}
    for name, role in (("er", "admin"), ("be", "bearbeiter")):
        uid = auth.create_user({"username": name, "pw_hash": auth.hash_pw("geheim123"), "role": role})
        h[name] = {"Authorization": "Bearer " + apitokens.create(uid, name, "write", 30)[0]}
    c = TestClient(main.app)
    url = "/api/log/settings"
    assert c.get(url, headers=h["er"]).json() == {"days": 90, "max_entries": 20000, "audit_days": 0, "audit_max": 5000}
    assert c.put(url, headers=h["be"], json={"days": 1}).status_code == 403
    for bad in ({"days": -1}, {"max_entries": 0}, {"audit_max": 10 ** 6}, {"audit_days": "x"}, {"days": True}, {"days": "7"}, {"days": 7.5}):
        assert c.put(url, headers=h["er"], json=bad).status_code == 422
    old = time.time() - 40 * 86400
    elog.event("programm", None, "m", "alt")
    elog.problem("verbindung", 1, "SPS", "besteht seit langem")
    elog.flush()
    elog.db.execute("UPDATE log SET last=? WHERE level != 'info'", (old,))
    auth.audit("er", "alte Aktion")
    store.db().execute("UPDATE audit SET ts=?", (old,))
    # nur ein Feld ändern: die anderen bleiben, gelöscht wird sofort und nur dort
    r = c.put(url, headers=h["er"], json={"days": 30})
    assert r.json() == {"days": 30, "max_entries": 20000, "audit_days": 0, "audit_max": 5000}
    assert [e["msg"] for e in entries()] == ["besteht seit langem"]
    assert "alte Aktion" in [a["action"] for a in auth.list_audit()]
    c.put(url, headers=h["er"], json={"audit_days": 30})
    assert [a["action"] for a in auth.list_audit()] == ["Aufbewahrung der Logs geändert"] * 2
    assert auth.list_audit()[0]["detail"].endswith(": audit_days 0 → 30")   # wer kürzt, ist zu sehen
    # 0 = ohne zeitliche Grenze; Unsinn in der Datenbank löscht nichts
    c.put(url, headers=h["er"], json={"audit_days": 0})
    store.db().execute("UPDATE audit SET ts=1")
    auth.prune_audit()
    assert len(auth.list_audit()) == 3
    store.set_setting("log_keep", {"days": "1", "max_entries": -5})
    assert eventlog.keep() == eventlog.KEEP_DEFAULT
