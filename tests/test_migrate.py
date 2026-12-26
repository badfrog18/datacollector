"""Übernahme alter Werte aus InfluxDB 2.x (app/migrate.py).

Die Datenbank-Tests brauchen DC_TEST_INFLUX und eine SQL-Datenbank (siehe test_retention.py und test_timescale.py).
Achtung: löscht dort die Tabelle mig_werte und die Measurements mig_*.
"""
import csv
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from app import migrate, retention, store  # noqa: E402
from app.targets import LAYOUT_COLS, LAYOUT_ROWS, TARGET_TYPES  # noqa: E402
from test_retention import _env, db  # noqa: E402,F401


# ------------------------------------------------------------------ ohne Datenbank
class _Resp:
    """Antwort von InfluxDB in kleinen Blöcken."""
    status_code = 200

    def __init__(self, text, size=7):
        self.raw, self.size = text.encode(), size

    def iter_content(self, _):
        for i in range(0, len(self.raw), self.size):
            yield self.raw[i:i + self.size]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def _source(monkeypatch, text):
    s = migrate.Source({"url": "http://x", "bucket": "b", "token": "t"})
    monkeypatch.setattr(s.s, "post", lambda *a, **k: _Resp(text))
    return s


def test_csv_typen_und_sonderzeichen(monkeypatch):
    text = ("#datatype,string,long,dateTime:RFC3339,string,string,string,string,double\r\n"
            ",result,table,_time,_field,_measurement,connection,ort,_value\r\n"
            ",_result,0,2026-12-01T00:00:00.123Z,P,pv,Wärme,,1.5\r\n\r\n"
            "#datatype,string,long,dateTime:RFC3339,string,string,string,string\r\n"
            ",result,table,_time,_value,_field,_measurement,connection\r\n"
            ',_result,1,2026-12-01T00:00:01Z,"a ""x"",\nb",S,pv,PV\r\n\r\n'
            "#datatype,string,long,dateTime:RFC3339,boolean,string,string,string\r\n"
            ",result,table,_time,_value,_field,_measurement,connection\r\n"
            ",_result,2,2026-12-01T00:00:01.123456789Z,true,B,pv,PV\r\n")
    t0 = 1796083200000
    assert list(_source(monkeypatch, text).values(0, 1)) == [
        (t0 + 123, "pv", "P", 1.5, (("connection", "Wärme"),)),
        (t0 + 1000, "pv", "S", 'a "x",\nb', (("connection", "PV"),)),
        (t0 + 1123, "pv", "B", True, (("connection", "PV"),))]


@pytest.mark.parametrize("anno", ["#datatype,string,string\r\n", ""])
def test_fehler_mitten_in_der_antwort(monkeypatch, anno):
    text = ("#datatype,string,long,double\r\n,result,table,_value\r\n,_result,0,1\r\n\r\n"
            + anno + ",error,reference\r\n,query terminated: out of memory,\r\n")
    with pytest.raises(RuntimeError, match="out of memory"):
        list(_source(monkeypatch, text).query("x"))
    assert csv.field_size_limit() >= 65536   # längster Textwert von InfluxDB


def _targets(**dst):
    a = store.create_target({"name": "Alt", "type": "influxdb", "enabled": False,
                             "params": _env("DC_TEST_INFLUX") or {"url": "http://127.0.0.1:9", "bucket": "b"}})
    b = store.create_target({"name": "Neu", "enabled": False, **dst})
    return a, b


def test_nur_passende_datenbanken(db):  # noqa: F811
    a, b = _targets(type="timescaledb", params={"layout": LAYOUT_COLS})
    for x, y, why in ((a, b, "Zeilenformat"), (b, a, "nur aus"), (a, a, "nur nach"), (a, 99, "nicht gefunden")):
        with pytest.raises(migrate.MigrationError, match=why):
            migrate.start(x, y)
    assert migrate.state() == {"status": "none"}


def test_marke(db):  # noqa: F811
    def mark(since, start, pos):
        migrate._mark({"sig": "s", "since": since, "start": start, "pos": pos})
        return store.get_setting(migrate.MARKS)["s"]
    assert mark(0, 100, 200) == {"from": 0, "until": 200}
    assert mark(0, 150, 300) == {"from": 0, "until": 300}
    assert mark(0, 100, 120) == {"from": 0, "until": 300}      # erneut geprüft: kein Rückschritt
    assert mark(500, 500, 600) == {"from": 500, "until": 600}  # Lücke 300-500 ist nicht erledigt


def test_aufbewahrung_begrenzt_zeitraum(db):  # noqa: F811
    _, b = _targets(type="timescaledb", params={"ret_enabled": True, "ret_raw_days": 30, "ret_hour_days": 0, "ret_delete_days": 90})
    assert abs(migrate._start_time(store.get_target(b), None) - (time.time() - 90 * 86400)) < 5


# ------------------------------------------------------------------ mit Datenbanken
@pytest.fixture(params=[("timescaledb", "DC_TEST_TIMESCALE"), ("postgres", "DC_TEST_POSTGRES"),
                        ("mariadb", "DC_TEST_MARIADB"), ("mssql", "DC_TEST_MSSQL")], ids=lambda p: p[0])
def pair(request, db, monkeypatch):  # noqa: F811
    """Gefüllte InfluxDB und leeres Ziel: 20 Tage, 2 Verbindungen, alle Datentypen, dazu fremde Daten."""
    typ, env = request.param
    if not _env("DC_TEST_INFLUX") or not _env(env):
        pytest.skip(f"DC_TEST_INFLUX und {env} nötig")
    monkeypatch.setattr(migrate, "MAX_ROWS", 900)
    monkeypatch.setattr(migrate, "RETRY_WAIT_S", 0.05)
    params = {**_env(env), "table": "mig_werte", "layout": LAYOUT_ROWS}
    a, b = _targets(type=typ, params=params)
    cid = store.create_connection({"name": "PV", "type": "simulator", "measurement": "mig_pv", "params": {}})
    store.create_variable(cid, {"name": "P", "params": {}, "unit": "W"})
    src = TARGET_TYPES["influxdb"](store.get_target(a)["params"])
    now = int(time.time())
    from influxdb_client import Point, WritePrecision
    from influxdb_client.client.write_api import SYNCHRONOUS
    with src._client() as c:
        for m in ("mig_pv", "mig_alt", "mig_fremd"):
            c.delete_api().delete("1970-01-01T00:00:00Z", "2100-01-01T00:00:00Z", f'_measurement="{m}"',
                                  bucket=src.params["bucket"], org=src.params["org"])
        c.write_api(write_options=SYNCHRONOUS).write(src.params["bucket"], src.params["org"], record=[
            Point("mig_fremd").tag("host", "x").field("v", 1.0).time(now - 5000, WritePrecision.S)])
    recs = [{"measurement": "mig_pv", "tags": {"connection": "PV"}, "ts_ms": (now - 20 * 86400 + i * 600) * 1000 + 7,
             "fields": {"P": i / 3, "Zahl": i, "An": i % 2 == 0}} for i in range(20 * 144 - 1)]
    recs += [{"measurement": "mig_alt", "tags": {"connection": "Gelöscht, ä", "ort": "Keller", "unit": "°C"},
              "ts_ms": (now - 9 * 86400 + i * 3600) * 1000, "fields": {"T": 20.5 + i, "Text": f'a "{i}",\nb'}} for i in range(100)]
    src.write(recs)
    src.close()
    tgt = TARGET_TYPES[typ](params)
    _sql(tgt, "DROP TABLE IF EXISTS mig_werte", fetch=False)
    yield a, b, tgt, recs
    migrate._stop.set()
    if migrate._thread:
        migrate._thread.join(20)
    _sql(tgt, "DROP TABLE IF EXISTS mig_werte", fetch=False)
    tgt.close()


def _sql(tgt, sql, fetch=True):
    tgt.close()
    c = tgt._conn()
    cur = c.cursor()
    cur.execute(sql)
    out = cur.fetchall() if fetch else None
    c.commit()
    tgt.close()
    return out


def _wait(timeout=60):
    migrate._thread.join(timeout)
    assert not migrate._thread.is_alive()
    return migrate.state()


def _rows(tgt):
    return sorted((tgt._ms(z), m, v, f, n, x, migrate._tags_key(t), e) for z, m, v, f, n, x, t, e in
                  _sql(tgt, "SELECT zeit, measurement, verbindung, feld, wert_num, wert_text, tags, einheit FROM mig_werte"))


def _expected(recs):
    unit = {"P": "W", "T": "°C", "Text": "°C"}
    out = []
    for r in recs:
        tags = {k: v for k, v in r["tags"].items() if k not in ("connection", "unit")}
        for f, v in r["fields"].items():
            out.append((r["ts_ms"], r["measurement"], r["tags"]["connection"], f, None if isinstance(v, str) else float(v),
                        v if isinstance(v, str) else None, migrate._tags_key(tags), unit.get(f)))
    return sorted(out)


def _same(got, want):
    """Zeilen vergleichen; Zahlen mit Toleranz."""
    assert len(got) == len(want)
    for g, w in zip(got, want):
        assert g[:4] == w[:4] and g[5:] == w[5:] and (g[4] == w[4] or abs(g[4] - w[4]) < 1e-9)


def test_uebernahme(pair):
    a, b, tgt, recs = pair
    p = migrate.preview(a, b)
    want = _expected(recs)
    assert p["values"] == len(want) and p["done_until"] is None
    assert [(s["measurement"], s["connection"]) for s in p["series"]] == [("mig_alt", "Gelöscht, ä"), ("mig_pv", "PV")]
    # parallel geschriebene Werte: Die letzten 3 Tage stehen schon im Ziel
    live = [r for r in recs if r["ts_ms"] > (time.time() - 3 * 86400) * 1000]
    for r in live:
        r["unit"] = "W" if r["measurement"] == "mig_pv" else "°C"
    n_live = sum(len(r["fields"]) for r in live)
    w = TARGET_TYPES[store.get_target(b)["type"]](store.get_target(b)["params"])
    w.write(live)
    w.close()
    migrate.start(a, b)
    st = _wait()
    assert (st["status"], st["error"], st["read"], st["existing"], st["written"]) == \
        ("done", None, len(want), n_live, len(want) - n_live), st
    got = _rows(tgt)
    _same([g[:7] for g in got], [x[:7] for x in want])
    # zweiter Lauf: nur die letzte Stunde, nichts doppelt
    migrate.start(a, b)
    st = _wait()
    assert st["status"] == "done" and st["written"] == 0 and st["read"] < 50
    # alles erneut prüfen, nachdem im Ziel ein Teil verschwunden ist
    _sql(tgt, "DELETE FROM mig_werte WHERE feld = 'Zahl'", fetch=False)
    migrate.start(a, b, full=True)
    st = _wait()
    assert st["status"] == "done" and st["written"] == sum("Zahl" in r["fields"] for r in recs)
    _same([g[:7] for g in _rows(tgt)], [x[:7] for x in want])


def test_abbruch_und_neustart(pair, monkeypatch):
    """Fehler mitten im Abschnitt, Anhalten und Programmende: am Ende steht jeder Wert genau einmal im Ziel."""
    a, b, tgt, recs = pair
    cls = TARGET_TYPES[store.get_target(b)["type"]]
    real, calls = cls.write, []
    monkeypatch.setattr(migrate, "BATCH", 200)

    def write(self, r):
        calls.append(len(r))
        real(self, r)
        if len(calls) == 3:
            raise ConnectionError("Antwort ging verloren")   # geschrieben, aber der Collector erfährt es nicht
        if len(calls) == 8:
            migrate._stop.set()       # Benutzer hält an
        if len(calls) == 15:
            migrate._shutdown = True  # Programmende
            migrate._stop.set()
    monkeypatch.setattr(cls, "write", write)
    migrate.start(a, b)
    assert _wait()["status"] == "stopped"
    migrate.start(a, b)
    st = _wait()
    assert st["status"] == "running" and 0 < st["pct"] < 100 and not migrate.busy(b)
    migrate.start_service()
    assert _wait()["status"] == "done"
    _same(_rows(tgt), _expected(recs))


def test_ziel_weg_und_geaendert(pair, monkeypatch):
    a, b, tgt, _ = pair
    cls = TARGET_TYPES[store.get_target(b)["type"]]
    monkeypatch.setattr(cls, "write", lambda self, r: (_ for _ in ()).throw(ConnectionError("weg")))
    monkeypatch.setattr(migrate, "RETRIES", 2)
    migrate.start(a, b)
    st = _wait()
    assert st["status"] == "error" and "weg" in st["error"]
    # Verdichtung ruht, solange die Übernahme läuft
    monkeypatch.setattr(migrate, "RETRIES", 99)
    monkeypatch.setattr(migrate, "RETRY_WAIT_S", 0.5)
    migrate.start(a, b)
    with pytest.raises(migrate.MigrationError, match="läuft schon"):
        migrate.start(a, b)
    assert migrate.busy(a) and migrate.busy(b)
    assert not retention._due({**store.get_target(b), "enabled": True}, time.time())
    t = store.get_target(b)
    store.update_target(b, {**t, "params": {**t["params"], "table": "mig_andere"}})
    st = _wait()
    assert st["status"] == "error" and "geändert" in st["error"]


def test_komprimiert(pair):
    a, b, tgt, _ = pair
    if tgt.type_id != "timescaledb":
        pytest.skip("nur TimescaleDB")
    migrate.start(a, b)
    assert _wait()["status"] == "done"
    ch = _sql(tgt, "SELECT is_compressed, range_end < now() - interval '7 days' FROM timescaledb_information.chunks "
                   "WHERE hypertable_name = 'mig_werte'")
    assert len(ch) >= 3 and all(c == old for c, old in ch)


def test_rechte():
    """Starten und Anhalten nur für Admins; Lese-Tokens dürfen nur zählen."""
    from app.web import guard
    for x in ("start", "stop", "preview"):
        assert guard._match(guard.ADMIN_ONLY, "POST", f"/api/migration/{x}")
        assert (f"/api/migration/{x}" in guard.TOKEN_READ_POSTS) == (x == "preview")
    assert not guard._match(guard.VIEWER_OK, "GET", "/api/migration")
