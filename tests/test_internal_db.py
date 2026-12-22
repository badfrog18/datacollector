"""Interne Datenbank (app/internal_db.py): Schreiben, Lesen, Höchstgröße, Aufbewahrung, Neuinstallation."""
import os
import sqlite3
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import auth, internal_db, retention, store  # noqa: E402
from app.internal_db import SqliteTarget  # noqa: E402

DAY = 86400


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    store.db()
    yield tmp_path
    if store._db is not None:
        store._db.close()
    store._db = None


def rec(ts, fields, conn="WR", meas="pv", unit=None, **tags):
    r = {"measurement": meas, "tags": {"connection": conn, **tags}, "fields": fields, "ts_ms": int(ts * 1000)}
    if unit:
        r["unit"] = unit
    return r


def tgt(**p):
    return SqliteTarget({"file": "messwerte.db", "max_mb": 1024, **p})


# ------------------------------------------------------------------ Einstellungen
def test_validate(db):
    SqliteTarget.validate({})
    SqliteTarget.validate({"file": "anlage_2.sqlite3", "max_mb": 0})
    for bad in ("../x.db", "/data/x.db", "a/b.db", "x.txt", "collector.db", "COLLECTOR.DB", ".db", "a b.db", "x.db\n\n.db"):
        with pytest.raises(ValueError):
            SqliteTarget.validate({"file": bad})
    for bad in (10, -1, "abc", float("nan"), float("inf")):
        with pytest.raises(ValueError):
            SqliteTarget.validate({"max_mb": bad})
    assert tgt().path == str(db / "messwerte.db")


def test_retention_defaults():
    f = {x.key: x.default for x in SqliteTarget.fields}
    assert f["ret_enabled"] is True and f["ret_raw_days"] == 30 and f["ret_step"] == "5 min"
    assert retention.cfg(internal_db.RETENTION_DEFAULTS)["enabled"]


# --------------------------------------------------------------- Schreiben/Lesen
def test_write_read(db):
    t = tgt()
    t0 = 1_700_000_000
    t.write([rec(t0 + i, {"p": float(i), "s": "an" if i % 2 else "aus", "b": i % 2 == 0, "nan": float("nan")}, unit="W")
             for i in range(120)])
    t.write([rec(t0 + 5, {"p": 99.0})])      # gleicher Zeitpunkt: ersetzt, nicht doppelt
    t.write([rec(t0 + 5, {"p": 1.0}, conn="Andere")])
    c = sqlite3.connect(db / "messwerte.db")
    assert c.execute("SELECT COUNT(*) FROM werte w JOIN serien s ON s.id=w.sid WHERE s.feld='p' "
                     "AND s.verbindung='WR'").fetchone()[0] == 120
    assert c.execute("SELECT einheit FROM serien WHERE feld='p' AND verbindung='WR'").fetchone()[0] == "W"
    assert c.execute("SELECT COUNT(*) FROM serien WHERE feld='nan'").fetchone()[0] == 0
    c.close()
    if os.name == "posix":
        assert os.stat(db / "messwerte.db").st_mode & 0o077 == 0
    r = tgt()
    h = r.history("pv", "WR", ["p", "fehlt"], t0, t0 + 119, 60)
    assert h["fehlt"] == []
    assert [x[0] for x in h["p"]] == [(t0 // 60) * 60000 + k * 60000 for k in range(len(h["p"]))]
    allv = [float(i) for i in range(120)]
    allv[5] = 99.0
    first = [v for i, v in enumerate(allv) if (t0 + i) // 60 == t0 // 60]
    assert h["p"][0][1] == pytest.approx(sum(first) / len(first))
    mx = r.history("pv", "WR", ["p"], t0, t0 + 119, 3600, "max")["p"]
    assert mx[0][1] == 119.0
    st = r.history("pv", "WR", ["p"], t0, t0 + 119, 3600, "stats")["p"][0]
    assert st[2] == 0.0 and st[3] == 119.0 and st[4] == 120
    assert r.history("pv", "WR", ["p"], t0, t0 + 119, 3600, "min")["p"][0][1] == 0.0
    ex = r.extremes("pv", "WR", ["p", "s"], t0, t0 + 200)
    assert set(ex) == {"p"}
    assert ex["p"]["max"] == 119.0 and ex["p"]["max_ms"] == (t0 + 119) * 1000 and ex["p"]["min_ms"] == t0 * 1000
    sf = {x["field"]: x for x in r.stored_fields(["pv", "anders"], "WR", t0, t0 + 200)}
    assert sf["p"]["count"] == 120 and sf["s"].get("text") and sf["b"]["count"] == 120
    assert sf["p"]["last_ms"] == (t0 + 119) * 1000
    assert r.stored_fields([], "WR", t0, t0 + 1) == []


def test_read_without_file(db):
    r = tgt(file="gibtsnicht.db")
    assert r.history("pv", "WR", ["p"], 0, 10, 1) == {"p": []}
    assert r.extremes("pv", "WR", ["p"], 0, 10) == {}
    assert r.stored_fields(["pv"], "WR", 0, 10) == []
    assert not (db / "gibtsnicht.db").exists()


def test_read_is_readonly_and_deadline(db):
    t = tgt()
    t.write([rec(1_700_000_000 + i, {"p": float(i)}) for i in range(5000)])
    r = tgt()
    r.deadline = time.monotonic() - 1
    with pytest.raises(TimeoutError):
        r.history("pv", "WR", ["p"], 1_700_000_000, 1_700_010_000, 1)
    c = r._reader()
    with pytest.raises(sqlite3.OperationalError):
        c.execute("DELETE FROM werte")


def test_tags_separate_series_merged_in_history(db):
    t = tgt()
    t.write([rec(1000, {"p": 1.0}, ort="a"), rec(1000, {"p": 3.0}, ort="b")])
    h = tgt().history("pv", "WR", ["p"], 0, 2000, 3600)
    assert h["p"] == [[0, 2.0]]


# --------------------------------------------------------------------- Größe
def test_trim_keeps_size(db):
    t = tgt(max_mb=50)
    t.max_bytes  # noqa: B018
    now = time.time()
    # 40 Tage × 24 h, je Stunde 40 Werte -> klein; Grenze künstlich klein setzen
    recs = [rec(now - (40 * DAY) + i * 900, {f"v{k}": float(i) for k in range(20)}) for i in range(40 * 96)]
    for i in range(0, len(recs), 1000):
        t.write(recs[i:i + 1000])
    c = t._conn()
    used = SqliteTarget.used_bytes(c)
    t.params["max_mb"] = used / 2 / 1048576 * 1.0001
    t.params["max_mb"] = max(t.params["max_mb"], 0.01)
    t.validate = lambda p: None   # Mindestgröße für den Test umgehen
    n = t.trim()
    assert n > 0 and t.trimmed
    assert SqliteTarget.used_bytes(c) <= t.max_bytes * internal_db.TRIM_TO + 65536
    lo, hi = SqliteTarget._bounds(c)
    assert hi == recs[-1]["ts_ms"] and lo > recs[0]["ts_ms"]


def fill(t, now, days=40, extra=()):
    """20 Variablen alle 15 min über `days` Tage, dazu einzelne Zeitpunkte (Ausreißer)."""
    recs = [rec(now - days * DAY + i * 900, {f"v{k}": float(i) for k in range(20)}) for i in range(days * 96)]
    recs += [rec(ts, {"v0": 1.0}) for ts in extra]
    t._next_trim = float("inf")
    for i in range(0, len(recs), 1000):
        t.write(recs[i:i + 1000])
    t.validate = lambda p: None   # Mindestgröße für den Test umgehen
    return t._conn()


def real(c, now):
    return c.execute("SELECT COUNT(*), MIN(zeit), MAX(zeit) FROM werte WHERE zeit > ? AND zeit <= ?",
                     ((now - 100 * DAY) * 1000, now * 1000)).fetchone()


@pytest.mark.parametrize("extra", [(), (0,), (86400 * 200,), ("+10y",), (0, "+10y"), ("+1h",)])
def test_trim_ignores_wrong_clock(db, extra):
    """Ein Wert von 1970 oder aus der Zukunft darf nicht dazu führen, dass die echten Werte gelöscht werden."""
    now = time.time()
    t = tgt()
    c = fill(t, now, extra=[now + {"+10y": 3650 * DAY, "+1h": 3600}[x] if isinstance(x, str) else x for x in extra])
    n0 = real(c, now)[0]
    t.params["max_mb"] = SqliteTarget.used_bytes(c) * 0.99 / 1048576
    n = t.trim()
    n1, lo, hi = real(c, now)
    assert n and SqliteTarget.used_bytes(c) <= t.max_bytes * internal_db.TRIM_TO
    assert 0.80 * n0 < n1 < 0.92 * n0, (n0, n1)     # nur was zum Ziel (90 %) fehlt
    assert hi > (now - 1800) * 1000 and lo > (now - 40 * DAY) * 1000
    # der alte Ausreißer ist weg, der aus der Zukunft bleibt (die Uhr könnte auch jetzt falsch gehen)
    assert c.execute("SELECT COUNT(*) FROM werte WHERE zeit < ?", ((now - 100 * DAY) * 1000,)).fetchone()[0] == 0
    fut = [x for x in extra if isinstance(x, str)]
    assert c.execute("SELECT COUNT(*) FROM werte WHERE zeit > ?", (now * 1000,)).fetchone()[0] == len(fut)
    assert ("Zukunft" in t.trimmed) == ("+10y" in fut)
    assert t.trim() == 0


def test_trim_with_clock_in_the_past_deletes_nothing_newer(db, monkeypatch):
    now = time.time()
    t = tgt()
    c = fill(t, now, days=10)
    n0 = real(c, now)[0]
    t.params["max_mb"] = SqliteTarget.used_bytes(c) / 2 / 1048576
    monkeypatch.setattr(internal_db.time, "time", lambda: 1000.0)   # Raspberry Pi ohne Uhr, noch nicht synchronisiert
    assert t.trim() == 0 and real(c, now)[0] == n0


def test_trim_long_texts_and_burst(db):
    """Lange Texte (viel mehr Byte je Wert) und viele Werte in derselben Minute: nicht zu viel löschen."""
    now = time.time()
    t = tgt()
    t._next_trim = float("inf")
    for d in range(10):
        t.write([rec(now - (10 - d) * DAY + i * 60, {"s": f"{i:04d}" + "x" * 900, "z": float(i)}) for i in range(600)])
    t.write([rec(now - 11 * DAY + i / 1000, {"b": float(i)}) for i in range(5000)])
    t.validate = lambda p: None
    c = t._conn()
    n0 = c.execute("SELECT COUNT(*) FROM werte WHERE txt IS NOT NULL").fetchone()[0]
    t.params["max_mb"] = SqliteTarget.used_bytes(c) * 0.99 / 1048576
    assert t.trim() > 5000
    n1 = c.execute("SELECT COUNT(*) FROM werte WHERE txt IS NOT NULL").fetchone()[0]
    assert 0.8 * n0 < n1 < n0


# ------------------------------------------------------------------ Datenträger
@pytest.fixture()
def disk(monkeypatch):
    from app import diskqueue
    state = {"free": 50 * 1024 ** 3}
    monkeypatch.setattr(diskqueue.shutil, "disk_usage",
                        lambda p: type("U", (), {"total": 100 * 1024 ** 3, "used": 0, "free": int(state["free"])}))
    return state


@pytest.mark.parametrize("max_mb", [0, 1024])
def test_disk_reserve(db, disk, max_mb):
    now = time.time()
    t = tgt(max_mb=max_mb)
    c = fill(t, now)
    n0 = real(c, now)[0]
    assert t.trim() == 0
    assert t.size()["limit_kind"] == ("max_size" if max_mb else "disk")
    disk["free"] = 200 * 1024 ** 2        # unter der Reserve (1 GB)
    s = t.size()
    file = os.path.getsize(db / "messwerte.db")
    assert s["limit_kind"] == "disk" and s["limit"] <= max(file, c.execute("PRAGMA page_count").fetchone()[0] * 4096)
    assert t.trim() > 0 and "Speicherplatz" in t.trimmed
    n1 = real(c, now)[0]
    assert n1 > 0.8 * n0
    # Datei bleibt gleich groß und hat Platz für neue Werte; ohne neue Werte wird nicht weiter gelöscht
    pages = c.execute("PRAGMA page_count").fetchone()[0]
    assert t.trim() == 0 and real(c, now)[0] == n1
    t.write([rec(now + i / 1000, {"neu": float(i)}) for i in range(1000)])
    assert c.execute("PRAGMA page_count").fetchone()[0] == pages


# --------------------------------------------------------------------- Dateiname
def test_windows_device_names():
    for bad in ("nul.db", "CON.sqlite", "com1.db", "lpt9.sqlite3", "aux.x.db", "prn.db"):
        with pytest.raises(ValueError):
            SqliteTarget.validate({"file": bad})
    for ok in ("null.db", "console.db", "com10.db", "aux-1.db"):
        SqliteTarget.validate({"file": ok})


# -------------------------------------------------------------- Aufbewahrung
def test_retention_compact_and_purge(db, monkeypatch):
    params = {"file": "messwerte.db", "max_mb": 1024, **internal_db.RETENTION_DEFAULTS,
              "ret_raw_days": 2, "ret_step": "5 min", "ret_hour_days": 5, "ret_delete_days": 8}
    tid = store.create_target({"name": "Intern", "type": "sqlite", "enabled": True, "params": params})
    t = store.get_target(tid)
    now = time.time()
    w = SqliteTarget(params)
    recs = []
    for i in range(int(10 * DAY / 60)):          # 10 Tage, jede Minute
        ts = now - 10 * DAY + i * 60
        recs.append(rec(ts, {"p": float(i % 10), "z": float(i), "s": f"t{i}"}))
    for i in range(0, len(recs), 2000):
        w.write(recs[i:i + 2000])
    monkeypatch.setattr(retention, "_meters", lambda: {("WR", "z")})
    pv = retention.preview(t)
    assert pv["units"][0]["unit"] == "messwerte.db" and pv["units"][0]["rows"] == 3 * len(recs)
    with pytest.raises(retention.RetentionError):
        retention.confirm(t, "falsch")
    retention.confirm(t, pv["fingerprint"])
    st = retention.run(t, budget_s=120)
    assert st["error"] is None and not st["backlog"], st
    assert st["last"]["purged"] > 0 and st["last"]["after"] < st["last"]["before"]
    c = w._conn()
    sid = {f: s for s, f in c.execute("SELECT id, feld FROM serien")}
    # nichts älter als 8 Tage
    assert c.execute("SELECT MIN(zeit) FROM werte").fetchone()[0] >= (now - 8 * DAY) * 1000 - 1
    # 5–8 Tage: Stundenwerte; Zähler z = Höchstwert, p = Mittel 4.5
    old = c.execute("SELECT zeit, num FROM werte WHERE sid=? AND zeit < ? ORDER BY zeit",
                    (sid["p"], (now - 6 * DAY) * 1000)).fetchall()
    assert all(z % 3600_000 == 0 for z, _ in old) and all(v == pytest.approx(4.5) for _, v in old)
    zz = c.execute("SELECT zeit, num FROM werte WHERE sid=? AND zeit < ? ORDER BY zeit",
                   (sid["z"], (now - 6 * DAY) * 1000)).fetchall()
    exp = {}
    for r in recs:
        h = r["ts_ms"] // 3600_000 * 3600_000
        exp[h] = max(exp.get(h, -1), r["fields"]["z"])
    assert zz and all(v == exp[z] for z, v in zz)
    # Texte: einer je Intervall
    assert c.execute("SELECT COUNT(*) FROM werte WHERE sid=? AND zeit < ?",
                     (sid["s"], (now - 6 * DAY) * 1000)).fetchone()[0] == len(old)
    # 2–5 Tage: 5-min-Werte
    mid = c.execute("SELECT zeit FROM werte WHERE sid=? AND zeit > ? AND zeit < ?",
                    (sid["p"], (now - 4.5 * DAY) * 1000, (now - 3 * DAY) * 1000)).fetchall()
    assert mid and all(z % 300_000 == 0 for (z,) in mid)
    # jünger: Rohwerte unverändert
    raw = c.execute("SELECT COUNT(*) FROM werte WHERE sid=? AND zeit > ?", (sid["p"], (now - DAY) * 1000)).fetchone()[0]
    assert raw >= 1439
    # zweiter Lauf ändert nichts
    st = retention.run(t, budget_s=120)
    assert st["last"]["chunks"] == 0 and st["last"]["purged"] == 0
    # Verlauf liest die verdichteten Werte
    h = SqliteTarget(params).history("pv", "WR", ["p"], now - 8 * DAY, now - 6 * DAY, 86400)
    assert h["p"] and all(x[1] == pytest.approx(4.5) for x in h["p"])


# ---------------------------------------------------------- Neuinstallation
def test_seed_new_install(db, monkeypatch):
    monkeypatch.delenv("INTERNAL_DB", raising=False)
    tid = internal_db.seed()
    t = store.get_target(tid)
    assert t["type"] == "sqlite" and t["enabled"] and t["name"] == "Interne Datenbank"
    assert retention.confirmed(t)       # Aufbewahrung ab Werk ist bestätigt
    assert internal_db.seed() is None   # nur einmal
    store.delete_target(tid)
    assert internal_db.seed() is None   # gelöscht bleibt gelöscht


def test_seed_existing_install(db, monkeypatch):
    monkeypatch.delenv("INTERNAL_DB", raising=False)
    store.create_target({"name": "Influx", "type": "influxdb", "enabled": True, "params": {}})
    assert internal_db.seed() is None
    assert [t["type"] for t in store.list_targets()] == ["influxdb"]


def test_seed_disabled(db, monkeypatch):
    monkeypatch.setenv("INTERNAL_DB", "0")
    assert internal_db.seed() is None
    assert store.list_targets() == []


# ------------------------------------------------------------------- API
@pytest.fixture()
def client(db):
    from fastapi.testclient import TestClient
    from app import main
    uid = auth.create_user({"username": "ad", "pw_hash": "", "role": "admin"})
    return TestClient(main.app, cookies={"dc_session": auth.new_session(uid)}, headers={"X-DC": "1"})


def test_api(client, db):
    r = client.post("/api/targets", json={"name": "X", "type": "sqlite", "enabled": True,
                                          "params": {"file": "../../etc/x.db"}})
    assert r.status_code == 400
    r = client.post("/api/targets", json={"name": "X", "type": "sqlite", "enabled": True,
                                          "params": {"file": "collector.db"}})
    assert r.status_code == 400
    r = client.post("/api/targets/test", json={"name": "X", "type": "sqlite", "enabled": True,
                                               "params": {"file": "m.db", "max_mb": 100}})
    assert r.json()["ok"] and "m.db" in r.json()["info"]
    r = client.post("/api/targets", json={"name": "X", "type": "sqlite", "enabled": False,
                                          "params": {"file": "m.db", "max_mb": 100}})
    tid = r.json()["id"]
    t0 = 1_700_000_000
    SqliteTarget({"file": "m.db"}).write([rec(t0 + i * 60, {"p": float(i)}) for i in range(60)])
    r = client.post("/api/history", json={"target": tid, "connection": "WR", "measurement": "pv", "fields": ["p"],
                                          "start": t0, "end": t0 + 3600, "points": 60})
    assert r.status_code == 200, r.text
    assert len(r.json()["series"]["p"]) >= 50
    assert any(x["type"] == "sqlite" for x in client.get("/api/history/series").json()["targets"])
    # Verbrauch aus Zählerstand (Höchstwert je Raster)
    r = client.post("/api/history/consumption", json={"target": tid, "connection": "WR", "measurement": "pv",
                                                      "fields": ["p"], "start": t0, "end": t0 + 2 * 3600,
                                                      "period": "stunde"})
    assert r.status_code == 200, r.text
    assert sum(x[2] for x in r.json()["bars"]["p"] if x[2] is not None) == pytest.approx(13.0)   # Stand 23 Uhr (59) − Stand 22 Uhr (46)


def test_file_only_once(client):
    def body(name, **p):
        return {"name": name, "type": "sqlite", "enabled": False, "params": p}
    a = client.post("/api/targets", json=body("A", file="m.db")).json()["id"]
    r = client.post("/api/targets", json=body("B", file=" M.db "))
    assert r.status_code == 400 and "„A“" in r.json()["detail"]
    b = client.post("/api/targets", json=body("B")).json()["id"]              # Standardname
    assert client.post("/api/targets", json=body("C", file="messwerte.db")).status_code == 400
    assert client.put(f"/api/targets/{b}", json=body("B", file="m.db")).status_code == 400
    assert client.put(f"/api/targets/{a}", json=body("A2", file="m.db", max_mb=100)).status_code == 200
    # Import: gleiche Datei unter anderem Namen wird dem vorhandenen Ziel zugeordnet statt doppelt angelegt
    data = {"targets": [{"id": 77, **body("Alt", file="m.db")}],
            "connections": [{"name": "V", "type": "simulator", "enabled": False, "interval_s": 5, "params": {},
                             "targets": [77], "variables": []}]}
    store.import_all(data)
    assert len(store.list_targets()) == 2
    assert store.list_connections()[0]["targets"] == [a]
