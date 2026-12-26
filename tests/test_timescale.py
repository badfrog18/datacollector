"""TimescaleDB als Schreibziel (app/timescale.py).

Die Datenbank-Tests brauchen einen Server mit der Erweiterung, z. B.
  docker run -d -p 5433:5432 -e POSTGRES_PASSWORD=pg -e POSTGRES_DB=dc timescale/timescaledb:latest-pg18
  DC_TEST_TIMESCALE='{"host":"127.0.0.1","port":5433,"database":"dc","user":"postgres","password":"pg"}'
Optional: DC_TEST_TIMESCALE_OSS (Image-Tag „-oss“, ohne Komprimierung) und DC_TEST_POSTGRES (ohne die Erweiterung).
Verlauf, Verdichtung und abgelehnte Werte prüfen test_history_db, test_retention und test_mssql_bcp mit.
Achtung: löscht dort die Tabellen ts_*.
"""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from app import retention, store  # noqa: E402
from app.targets import LAYOUT_COLS, LAYOUT_ROWS, TARGET_TYPES, PostgresTarget  # noqa: E402
from app.timescale import TimescaleTarget  # noqa: E402
from test_retention import DAY, P, _env, db  # noqa: E402,F401


# ------------------------------------------------------------------ ohne Datenbank
def test_typ_eingetragen():
    assert TARGET_TYPES["timescaledb"] is TimescaleTarget
    keys = [f.key for f in TimescaleTarget.fields]
    assert len(keys) == len(set(keys)) and {"compress_days", "chunk_days", "sslmode", "ret_enabled"} <= set(keys)
    assert not {"compress_days", "chunk_days"} & {f.key for f in PostgresTarget.fields}


def test_validate():
    v = TimescaleTarget.validate
    for ok in ({}, {"compress_days": 0}, {"compress_days": "30", "chunk_days": "1"}, {"compress_days": "", "chunk_days": None}):
        v(ok)
    for bad in ({"compress_days": -1}, {"compress_days": 1.5}, {"compress_days": "x"}, {"compress_days": "nan"},
                {"chunk_days": 0}, {"chunk_days": 366}, {"chunk_days": "inf"}):
        with pytest.raises(ValueError):
            v(bad)


def test_ohne_spalte_id():
    t = TimescaleTarget({})
    for sql in (t._create_sql("x")[0], t._create_wide_sql("x")[0]):
        assert "PRIMARY KEY" not in sql and " id " not in sql and "zeit TIMESTAMPTZ NOT NULL" in sql


def test_nicht_vorgeladen():
    """Datenordner aus einem Image ohne TimescaleDB: Die Meldung nennt den Ausweg."""
    class Conn:
        def execute(self, sql, *a):
            if sql.startswith("CREATE EXTENSION"):
                raise RuntimeError('extension "timescaledb" must be preloaded\nHINT: ...')
            self.row = (1,) if "pg_available_extensions" in sql else None
            return self

        def fetchone(self):
            return self.row
    with pytest.raises(ValueError, match="ALTER SYSTEM SET shared_preload_libraries"):
        TimescaleTarget({})._check_extension(Conn())


# ------------------------------------------------------------------ mit Datenbank
def _params(env="DC_TEST_TIMESCALE", **kw):
    base = _env(env)
    if not base:
        pytest.skip(f"{env} nicht gesetzt")
    return {**base, "table": "ts_werte", "layout": LAYOUT_ROWS, **kw}


def _sql(params, sql, args=()):
    """Abfrage mit eigener Verbindung, außerhalb des Collectors."""
    import psycopg
    with psycopg.connect(host=params["host"], port=params["port"], dbname=params["database"], user=params["user"],
                         password=params["password"], autocommit=True) as c:
        cur = c.execute(sql, args)
        return cur.fetchall() if cur.description else None


def _drop(params):
    _sql(params, f"DROP TABLE IF EXISTS {params['table']}")


def _recs(start, n, step=10, fields=lambda i: {"P": float(i % 60), "E": float(i)}):
    return [{"measurement": "m", "tags": {"connection": "PV"}, "fields": fields(i), "ts_ms": int((start + i * step) * 1000)}
            for i in range(n)]


def _write(params, recs):
    t = TimescaleTarget(params)
    try:
        t.write(recs)
    finally:
        t.close()


def _policy(params):
    return _sql(params, "SELECT extract(day from (config->>'compress_after')::interval)::int FROM "
                        "timescaledb_information.jobs WHERE hypertable_name = %s AND config ? 'compress_after'",
                (params["table"],))


def _compress_job(params):
    """Den Hintergrundauftrag der Datenbank sofort ausführen."""
    job, = _sql(params, "SELECT job_id FROM timescaledb_information.jobs WHERE hypertable_name = %s "
                        "AND config ? 'compress_after'", (params["table"],))[0]
    _sql(params, f"CALL run_job({job})")


def _chunks(params):
    return [r[0] for r in _sql(params, "SELECT is_compressed FROM timescaledb_information.chunks "
                                       "WHERE hypertable_name = %s ORDER BY range_start", (params["table"],))]


@pytest.mark.parametrize("layout", [LAYOUT_ROWS, LAYOUT_COLS])
def test_einstellungen_abgleichen(layout):
    p = _params(layout=layout)
    _drop(p)
    now = time.time()
    _write(p, _recs(now, 3))
    assert _policy(p) == [(7,)]
    _write({**p, "compress_days": 30, "chunk_days": 1}, _recs(now + 100, 3))
    assert _policy(p) == [(30,)]
    assert _sql(p, "SELECT extract(day from time_interval)::int FROM timescaledb_information.dimensions "
                   "WHERE hypertable_name = 'ts_werte'") == [(1,)]
    _write({**p, "compress_days": 0}, _recs(now + 200, 3))
    assert _policy(p) == []
    _write(p, _recs(now + 300, 3))
    assert _policy(p) == [(7,)]
    _drop(p)


@pytest.mark.parametrize("layout", [LAYOUT_ROWS, LAYOUT_COLS])
def test_komprimiert_lesen_und_nachschreiben(layout):
    p = _params(layout=layout, chunk_days=1)
    _drop(p)
    start = time.time() // DAY * DAY - 20 * DAY
    _write(p, _recs(start, 8000))
    _compress_job(p)
    assert _chunks(p) == [True]
    t = TimescaleTarget(p)
    try:
        t.write(_recs(start + 5, 10))       # Nachzügler aus dem Puffer
        t.write(_recs(start + 81000, 5, fields=lambda i: {"Neu": 1.0, "Text": "an"}))   # neue Spalten im Spaltenformat
        h = t.history("m", "PV", ["P", "Neu"], start, start + DAY - 1, DAY, "stats")
        assert h["P"][0][4] == 8010 and h["Neu"][0][4] == 5
        ex = t.extremes("m", "PV", ["E"], start, start + DAY)
        assert ex["E"]["max_ms"] == int((start + 79990) * 1000)
        assert t.size()["used"] > 0
    finally:
        t.close()
    _compress_job(p)
    assert _chunks(p) == [True]
    _drop(p)


@pytest.mark.parametrize("layout", [LAYOUT_ROWS, LAYOUT_COLS])
def test_verdichten_und_loeschen_komprimiert(db, layout):   # noqa: F811
    """Mehr als 100.000 Zeilen je Abschnitt: über der Grenze, an der TimescaleDB ab Werk abbricht."""
    p = _params(layout=layout, chunk_days=1)
    _drop(p)
    cid = store.create_connection({"name": "PV", "type": "simulator", "measurement": "m", "params": {}})
    for v in ("P", "E"):
        store.create_variable(cid, {"name": v, "params": {}})
    now = time.time()
    t40, t50 = (retention._floor(now - d * DAY, DAY) for d in (40, 50))
    many = {LAYOUT_ROWS: 6, LAYOUT_COLS: 1}[layout]
    n = 21600 if layout == LAYOUT_ROWS else 120000
    step = 21600 / n
    _write(p, _recs(t40, n, step, lambda i: {"P": float(i % 60), "E": float(i), **{f"x{k}": 1.0 for k in range(many - 1)}}))
    _write(p, _recs(t50, 100))
    _compress_job(p)
    assert _chunks(p) == [True, True]
    tid = store.create_target({"name": "T", "type": "timescaledb", "enabled": True,
                               "params": {**p, **P(ret_step="5 min", ret_delete_days=45)}})
    t = store.get_target(tid)
    st = retention.run(t)
    assert st["error"] is None, st["error"]
    assert st["last"]["purged"] > 0
    assert len(_chunks(p)) == 1          # alter Abschnitt ganz entfernt
    tgt = TimescaleTarget(p)
    try:
        assert len(tgt.history("m", "PV", ["P"], t40, t40 + 21599, 1)["P"]) == 72
        assert tgt.history("m", "PV", ["P"], t50, t50 + DAY, 1)["P"] == []
    finally:
        tgt.close()
    _compress_job(p)
    assert _chunks(p) == [True]
    _drop(p)


def test_vorhandene_postgres_tabelle():
    p = _params()
    _drop(p)
    pg = PostgresTarget(p)
    pg.test()                               # leere Tabelle mit Primärschlüssel: wird umgestellt
    _write(p, _recs(time.time(), 3))
    assert _policy(p) == [(7,)]
    _drop(p)
    pg.write(_recs(time.time(), 3))         # mit Werten: nicht ungefragt umbauen
    pg.close()
    with pytest.raises(ValueError, match="keine Hypertable"):
        _write(p, _recs(time.time(), 3))
    # Umstellung von Hand wie im Changelog beschrieben
    _sql(p, "ALTER TABLE ts_werte DROP COLUMN id")
    _sql(p, "SELECT create_hypertable('ts_werte', 'zeit', chunk_time_interval => INTERVAL '7 days', "
            "create_default_indexes => false, migrate_data => true)")
    _write(p, _recs(time.time(), 3))
    assert _policy(p) == [(7,)] and _sql(p, "SELECT count(*) FROM ts_werte") == [(12,)]
    _drop(p)


def test_erweiterung_wird_eingeschaltet():
    p = _params(database="ts_neu")
    admin = _params()
    _sql(admin, "DROP DATABASE IF EXISTS ts_neu")
    _sql(admin, "CREATE DATABASE ts_neu TEMPLATE template0")
    try:
        t = TimescaleTarget(p)
        info = t.test()["info"]
        t.close()
        assert "TimescaleDB 2." in info and "Apache" not in info
        # anderes Schema, das nicht im Suchpfad steht
        _drop(p)
        _sql(p, "DROP EXTENSION timescaledb")
        _sql(p, "CREATE SCHEMA tsdb")
        _sql(p, "CREATE EXTENSION timescaledb SCHEMA tsdb")
        _write(p, _recs(time.time(), 3))
        assert _policy(p) == [(7,)]
    finally:
        _sql(admin, "DROP DATABASE ts_neu WITH (FORCE)")


def test_einstellungen_scheitern_schreiben_geht(monkeypatch):
    """Lassen sich die Einstellungen nicht ändern, wird trotzdem geschrieben (und nur einmal gewarnt)."""
    p = _params()
    _drop(p)
    monkeypatch.setattr(TimescaleTarget, "_apply_settings", lambda self, cur, *a: cur.execute("SELECT 1/0"))
    t = TimescaleTarget(p)
    try:
        t.write(_recs(time.time(), 3))
        assert ("ts_werte", "settings") in t._warned
    finally:
        t.close()
    assert len(_chunks(p)) == 1 and _sql(p, "SELECT count(*) FROM ts_werte") == [(6,)]
    _drop(p)


def test_apache_ausgabe():
    p = _params("DC_TEST_TIMESCALE_OSS")
    _drop(p)
    t = TimescaleTarget(p)
    try:
        assert "nicht komprimieren" in t.test()["info"]
        t.write(_recs(time.time(), 3))
        assert t._warned == set()
    finally:
        t.close()
    assert len(_chunks(p)) == 1
    _drop(p)


def test_postgres_ohne_erweiterung():
    p = _params("DC_TEST_POSTGRES")
    with pytest.raises(ValueError, match="nicht installiert"):
        TimescaleTarget(p).test()
