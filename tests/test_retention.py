"""Tests für Aufbewahrung und Verdichtung (app/retention.py).

Ausführen:  python -m pytest tests
Die Datenbank-Tests laufen nur, wenn eine Test-Datenbank per Umgebungsvariable angegeben ist (JSON mit den
Ziel-Parametern), z. B.
  DC_TEST_INFLUX='{"url":"http://127.0.0.1:8086","org":"test","bucket":"dc","token":"..."}'
  DC_TEST_POSTGRES='{"host":"127.0.0.1","database":"dc","user":"postgres","password":"pg"}'
  DC_TEST_TIMESCALE='{"host":"127.0.0.1","port":5433,"database":"dc","user":"postgres","password":"pg"}'
  DC_TEST_MARIADB='{"host":"127.0.0.1","database":"dc","user":"root","password":"root"}'
  DC_TEST_MSSQL='{"host":"127.0.0.1","database":"master","user":"sa","password":"..."}'
Achtung: Die Tests löschen in diesen Datenbanken die Testdaten (Measurement/Tabelle rt_*).
"""
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import retention, store  # noqa: E402
from app.targets import LAYOUT_COLS, LAYOUT_ROWS, SPLIT_MEAS, SPLIT_ONE, TARGET_TYPES  # noqa: E402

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


def P(**kw):
    return {"ret_enabled": True, "ret_raw_days": 30, "ret_step": "1 min", "ret_hour_days": 0, "ret_delete_days": 0, **kw}


# ------------------------------------------------------------------ Einstellungen
def test_aus_ist_standard():
    c = retention.cfg({})
    assert c["enabled"] is False
    for cls in TARGET_TYPES.values():
        if not cls.supports_retention:   # InfluxDB 3 (tests/test_influx3.py)
            continue
        f = {x.key: x for x in cls.fields}
        # Ausnahme interne Datenbank: eigene Datei des Collectors, Aufbewahrung ab Werk an (tests/test_internal_db.py)
        assert f["ret_enabled"].default is (cls.type_id == "sqlite")


def test_pruefung():
    assert retention.cfg(P())["interval"] == 60
    for bad in (P(ret_raw_days=0), P(ret_raw_days=-1), P(ret_raw_days="x"), P(ret_raw_days=1.5),
                P(ret_step="2 min"), P(ret_hour_days=20), P(ret_delete_days=30), P(ret_hour_days=90, ret_delete_days=60)):
        with pytest.raises(retention.RetentionError):
            retention.cfg(bad)
    # ausgeschaltet: Tage werden nicht gegeneinander geprüft
    assert retention.cfg({**P(ret_delete_days=5), "ret_enabled": False})["enabled"] is False


def test_stufen():
    assert retention.stages(retention.cfg(P())) == [(30, 60)]
    assert retention.stages(retention.cfg(P(ret_hour_days=365))) == [(365, 3600), (30, 60)]
    assert retention.stages(retention.cfg(P(ret_step="1 h", ret_hour_days=365))) == [(30, 3600)]


def test_bestaetigung_haengt_an_einstellung_und_ort(db):
    tid = store.create_target({"name": "PG", "type": "postgres", "enabled": True,
                               "params": {"host": "a", "database": "d", "user": "u", **P()}})
    t = store.get_target(tid)
    assert not retention.confirmed(t)
    fp = retention.fingerprint(t)
    with pytest.raises(retention.RetentionError):
        retention.confirm(t, "falsch")
    retention.confirm(t, fp)
    assert retention.confirmed(t) and retention.info(t)["confirmed"]
    # Passwort ändern: bleibt bestätigt; Datenbank oder Tage ändern: neue Bestätigung nötig
    for k, v, still in (("password", "neu", True), ("database", "andere", False), ("ret_raw_days", 31, False)):
        t2 = {**t, "params": {**t["params"], k: v}}
        assert retention.confirmed(t2) is still, k
        assert retention.info(t2)["changed"] is (not still)
    retention.forget(tid)
    assert not retention.confirmed(t)


def test_nicht_bestaetigt_laeuft_nicht(db):
    tid = store.create_target({"name": "PG", "type": "postgres", "enabled": True,
                               "params": {"host": "a", "database": "d", "user": "u", **P()}})
    assert not retention._due(store.get_target(tid), time.time())
    store.set_setting(f"retention_ok:{tid}", retention.fingerprint(store.get_target(tid)))
    assert retention._due(store.get_target(tid), time.time())
    store.update_target(tid, {**store.get_target(tid), "enabled": False})
    assert not retention._due(store.get_target(tid), time.time())


# ------------------------------------------------------------------ echte Datenbanken
def _env(name):
    raw = os.environ.get(name)
    return json.loads(raw) if raw else None


DBS = [("influxdb", "DC_TEST_INFLUX", {}),
       ("postgres", "DC_TEST_POSTGRES", {"layout": LAYOUT_ROWS}),
       ("postgres", "DC_TEST_POSTGRES", {"layout": LAYOUT_COLS, "split": SPLIT_MEAS, "prefix": "rt_"}),
       ("timescaledb", "DC_TEST_TIMESCALE", {"layout": LAYOUT_ROWS, "chunk_days": 1}),
       ("timescaledb", "DC_TEST_TIMESCALE", {"layout": LAYOUT_COLS, "split": SPLIT_MEAS, "prefix": "rt_", "chunk_days": 1}),
       ("mariadb", "DC_TEST_MARIADB", {"layout": LAYOUT_ROWS}),
       ("mariadb", "DC_TEST_MARIADB", {"layout": LAYOUT_COLS}),
       ("mssql", "DC_TEST_MSSQL", {"layout": LAYOUT_ROWS}),
       ("mssql", "DC_TEST_MSSQL", {"layout": LAYOUT_COLS, "split": SPLIT_MEAS, "prefix": "rt_"})]


def _cleanup(typ, params, meas):
    tgt = TARGET_TYPES[typ](params)
    try:
        if typ == "influxdb":
            with tgt._client() as c:
                c.delete_api().delete("1970-01-01T00:00:00Z", "2100-01-01T00:00:00Z", f'_measurement="{meas}"',
                                      bucket=params["bucket"], org=params.get("org") or "")
            return
        t = tgt.table_for(meas)
        c = tgt._conn()
        cur = c.cursor()
        cur.execute(f"DROP TABLE IF EXISTS {tgt.q(t)}")
        c.commit()
    finally:
        tgt.close()


@pytest.mark.parametrize("typ,env,extra", DBS, ids=[f"{d[0]}-{i}" for i, d in enumerate(DBS)])
def test_verdichten_echt(db, typ, env, extra):
    base = _env(env)
    if not base:
        pytest.skip(f"{env} nicht gesetzt")
    meas = "rt_pv"
    params = {**base, **({"split": SPLIT_ONE, "table": "rt_messwerte"} if typ != "influxdb" else {}), **extra}
    _cleanup(typ, params, meas)
    cid = store.create_connection({"name": "PV", "type": "simulator", "measurement": meas, "params": {}})
    store.create_variable(cid, {"name": "P", "params": {}})
    store.create_variable(cid, {"name": "E", "params": {}, "meter": {"kind": "strom_bezug"}})
    store.create_variable(cid, {"name": "Zustand", "params": {}})

    now = time.time()
    # Abschnittsgrenzen (6 h, UTC) treffen: 40 Tage, 32 Tage, 2 Tage alt
    t40 = retention._floor(now - 40 * DAY, retention.CHUNK_S) + 3600
    t32 = retention._floor(now - 32 * DAY, retention.CHUNK_S) + 3600
    t2 = retention._floor(now - 2 * DAY, retention.CHUNK_S) + 3600
    recs = []
    for base_ts in (t40, t32, t2):
        for i in range(0, 7200, 10):          # 2 h alle 10 s
            ts = base_ts + i
            recs.append({"measurement": meas, "tags": {"connection": "PV", "ort": "dach"},
                         "fields": {"P": float(i % 120), "E": 1000.0 + i / 10, "Anzahl": int(i // 60)}, "ts_ms": ts * 1000,
                         "unit": "W"})
        recs.append({"measurement": meas, "tags": {"connection": "PV", "ort": "dach"},
                     "fields": {"Zustand": "an"}, "ts_ms": (base_ts + 5) * 1000})
    tgt = TARGET_TYPES[typ](params)
    tgt.write(recs)
    tgt.close()

    tid = store.create_target({"name": "T", "type": typ, "enabled": True,
                               "params": {**params, **P(ret_hour_days=35)}})
    t = store.get_target(tid)
    pv = retention.preview(t)
    assert pv["fingerprint"] == retention.fingerprint(t)
    raw_before = sum(i["values"] for u in pv["units"] for i in u["items"] if i["what"] == "Verdichten auf 1 min")
    assert raw_before > 0
    retention.confirm(t, pv["fingerprint"])

    st = retention.run(t)
    assert st["error"] is None, st["error"]
    assert st["last"]["chunks"] >= 2

    def hist(field, start, end, bucket, agg="mean"):
        tg = TARGET_TYPES[typ](params)
        try:
            return tg.history(meas, "PV", [field], start, end, bucket, agg)[field]
        finally:
            tg.close()

    # 40 Tage alt: Stundenmittel, Zähler = Höchstwert
    h = hist("P", t40, t40 + 7200, 1)
    assert len(h) == 2 and all(abs(v - 55) < 1e-6 for _, v in h), h
    assert [x[0] // 1000 for x in h] == [t40, t40 + 3600]
    e = hist("E", t40, t40 + 7200, 1, "max")
    assert [round(v, 1) for _, v in e] == [1359.0, 1719.0]
    # 32 Tage alt: Minutenmittel
    m = hist("P", t32, t32 + 7200, 1)
    assert len(m) == 120 and abs(m[0][1] - 25) < 1e-6
    # Einheit bleibt erhalten (SQL Zeilenformat, Spalte einheit)
    if typ != "influxdb" and extra.get("layout") == LAYOUT_ROWS:
        tg = TARGET_TYPES[typ](params)
        c = tg._conn()
        cur = c.cursor()
        cur.execute(f"SELECT COUNT(*), COUNT(einheit) FROM {tg.q(tg.table_for(meas))} WHERE feld = 'P'")
        n, nu = cur.fetchone()
        c.rollback()
        tg.close()
        assert n == nu and n == 2 + 120 + 720, (n, nu)
    # 2 Tage alt: unverändert
    assert len(hist("P", t2, t2 + 7200, 1)) == 720

    # Typen bleiben erhalten (InfluxDB lehnt sonst Ganzzahl nach Kommazahl im selben Shard ab)
    tg = TARGET_TYPES[typ](params)
    tg.write([{"measurement": meas, "tags": {"connection": "PV", "ort": "dach"},
               "fields": {"Anzahl": 7, "Zustand": "aus"}, "ts_ms": (t40 + 7300) * 1000}])
    tg.close()

    # zweiter Lauf: nichts mehr zu tun (auch nach Neu-Prüfung von vorn)
    store.set_setting(f"retention_state:{tid}", {"wm": {}})
    st = retention.run(t)
    assert st["error"] is None and st["last"]["chunks"] == 0, st

    # Löschen nach 38 Tagen: Stundenwerte weg, Rest bleibt
    store.update_target(tid, {**t, "params": {**t["params"], "ret_delete_days": 38}})
    t = store.get_target(tid)
    assert not retention.confirmed(t)
    retention.confirm(t, retention.fingerprint(t))
    st = retention.run(t)
    assert st["error"] is None, st["error"]
    assert hist("P", t40, t40 + 7200, 1) == []
    assert len(hist("P", t32, t32 + 7200, 1)) == 120
    _cleanup(typ, params, meas)


def test_influx_journal_nach_absturz(db, monkeypatch):
    params = _env("DC_TEST_INFLUX")
    if not params:
        pytest.skip("DC_TEST_INFLUX nicht gesetzt")
    meas = "rt_journal"
    _cleanup("influxdb", params, meas)
    cid = store.create_connection({"name": "J", "type": "simulator", "measurement": meas, "params": {}})
    store.create_variable(cid, {"name": "P", "params": {}})
    t0 = retention._floor(time.time() - 40 * DAY, retention.CHUNK_S) + 600
    tgt = TARGET_TYPES["influxdb"](params)
    tgt.write([{"measurement": meas, "tags": {"connection": "J"}, "fields": {"P": float(i)}, "ts_ms": (t0 + i) * 1000}
               for i in range(0, 600, 10)])
    tid = store.create_target({"name": "I", "type": "influxdb", "enabled": True, "params": {**params, **P()}})
    t = store.get_target(tid)
    retention.confirm(t, retention.fingerprint(t))

    calls = {"n": 0}
    orig = retention.InfluxBackend._write

    def crash(self, recs):   # Absturz nach dem Löschen, vor dem Schreiben
        calls["n"] += 1
        if calls["n"] == 1 and recs:
            raise RuntimeError("Absturz")
        return orig(self, recs)
    monkeypatch.setattr(retention.InfluxBackend, "_write", crash)
    st = retention.run(t)
    assert "Absturz" in st["error"]
    assert retention.info(t)["journal"]
    assert tgt.history(meas, "J", ["P"], t0, t0 + 600, 1)["P"] == []   # Rohwerte schon gelöscht
    st = retention.run(t)
    assert st["error"] is None and not retention.info(t)["journal"]
    h = tgt.history(meas, "J", ["P"], t0, t0 + 600, 1)["P"]
    assert len(h) == 10 and h[0][1] == 25.0
    tgt.close()
    _cleanup("influxdb", params, meas)
