"""Übernahme von Werten zwischen Datenbanken (app/migrate.py, app/migrate_io.py).

Die Datenbank-Tests brauchen DC_TEST_INFLUX, DC_TEST_INFLUX3, DC_TEST_TIMESCALE, DC_TEST_POSTGRES, DC_TEST_MARIADB bzw.
DC_TEST_MSSQL (siehe test_retention.py, test_timescale.py und test_influx3.py). Geprüft wird jede Kombination, für die
beide Datenbanken angegeben sind; die interne Datenbank ist immer dabei.
Achtung: löscht dort die Tabellen und Measurements mig_*. Parallele Läufe brauchen je eigene Datenbanken.
"""
import csv
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from app import migrate, migrate_io, retention, store  # noqa: E402
from app.targets import LAYOUT_COLS, LAYOUT_ROWS, SPLIT_MEAS, TARGET_TYPES  # noqa: E402
from test_retention import _env, db  # noqa: E402,F401


# ------------------------------------------------------------------ ohne Datenbank
class _Resp:
    """Antwort von InfluxDB in kleinen Blöcken; raw wie bei urllib3."""
    def __init__(self, text, size=7, status=200):
        self.body, self.size, self.status_code, self.reason, self.raw = text.encode(), size, status, "Fehler", self

    def read1(self, amt, decode_content=None):
        part, self.body = self.body[:self.size], self.body[self.size:]
        return part

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


class _Endless(_Resp):
    """Gegenstelle, die nie aufhört zu senden. sent = gelesene Bytes."""
    def __init__(self, start, block, status=200):
        super().__init__(start, 65536, status)
        self.block, self.sent = block, 0

    def read1(self, amt, decode_content=None):
        self.sent += len(self.block)
        assert self.sent < 200_000_000, "liest ohne Grenze"
        return super().read1(amt) or self.block


def _source(monkeypatch, text):
    names = migrate_io.Names.__new__(migrate_io.Names)
    s = migrate_io.make({"type": "influxdb", "params": {"url": "http://x", "bucket": "b", "token": "t"}}, names)
    monkeypatch.setattr(s.s, "post", lambda *a, **k: _Resp(text))
    return s


def test_endlose_antwort(monkeypatch):
    """Zeile ohne Ende, Datensatz mit endlos vielen Zeilen, Fehlertext ohne Ende: abbrechen statt Speicher füllen."""
    s = _source(monkeypatch, "")
    head = "#datatype,string,long\n,result,_value\n,x,"
    for start, block, status, err in ((head, b"a" * 65536, 200, ValueError), (head, b'"\n",' * 9000, 200, ValueError),
                                      ("", b"a" * 65536, 500, RuntimeError)):
        r = _Endless(start, block, status)
        monkeypatch.setattr(s.s, "post", lambda *a, r=r, **k: r)
        with pytest.raises(err):
            list(s.query("x"))
        assert r.sent < 2 * migrate_io.ROW_MAX
    monkeypatch.setattr(migrate_io, "QUERY_S", -1)
    with pytest.raises(TimeoutError):
        list(migrate_io._Lines(_Resp("a\nb\n"), 100))


def test_zu_viele_werte_brechen_ab(monkeypatch):
    """Die Quelle zählt einen Wert und liefert endlos viele."""
    import itertools
    from types import SimpleNamespace as NS
    monkeypatch.setattr(migrate, "MAX_ROWS", 100)
    src = NS(values=lambda a, b: ((i, "m", "c", "f", 1.0, (), "") for i in itertools.count()))
    tgt = NS(values=lambda a, b: iter(()), prepare=lambda t: None, key=lambda *k: k, kind=lambda *k: None)
    names = NS(_live=lambda: None, own_unit=set(), units={}, bools=set())
    with pytest.raises(RuntimeError, match="mehr Werte"):
        migrate._copy(src, tgt, names, 0, 1, 1, 1)


def test_sql_namen_maskiert():
    for typ, name, want in (("mssql", "a]b", "[a]]b]"), ("mariadb", "a`b", "`a``b`"), ("postgres", 'a"b', '"a""b"'),
                            ("timescaledb", 'a"b', '"a""b"')):
        t = TARGET_TYPES[typ]({"host": "x", "database": "d", "user": "u"})
        assert t.q(name) == want and t.q("messwerte").strip('[]`"') == "messwerte"


def test_nur_eigene_tabellen_und_spalten(monkeypatch):
    names = migrate_io.Names.__new__(migrate_io.Names)
    monkeypatch.setattr(migrate_io.store, "list_targets", lambda: [])
    io_ = migrate_io.make({"type": "postgres", "params": {"split": SPLIT_MEAS, "layout": LAYOUT_COLS}}, names)
    cols = ("zeit", "verbindung", "tags", "vorlauf", 'x" ; --')
    monkeypatch.setattr(io_, "_rows", lambda *a: iter([(t, c) for t in ("heizung", 'heizung" where f() --') for c in cols]))
    ts = io_._tables()
    assert list(ts) == ["heizung"] and io_._wide_cols(ts["heizung"]) == ["vorlauf"]


def test_datenbank_nummer_begrenzt():
    from pydantic import ValidationError
    from app.web.databases import MigrationIn
    for bad in ({"source": 2**63, "target": 1}, {"source": 1, "target": -1}):
        with pytest.raises(ValidationError):
            MigrationIn(**bad)


def test_vorschau_nur_einmal_gleichzeitig():
    with migrate._preview_lock:
        with pytest.raises(migrate.MigrationBusy):
            migrate.preview(1, 2)
    with pytest.raises(migrate.MigrationError) as e:   # Sperre wieder frei
        migrate.preview(2**62, 2**62)
    assert not isinstance(e.value, migrate.MigrationBusy)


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
        (t0 + 123, "pv", "Wärme", "P", 1.5, (), None),
        (t0 + 1000, "pv", "PV", "S", 'a "x",\nb', (), None),
        (t0 + 1123, "pv", "PV", "B", True, (), None)]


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


def test_quelle_und_ziel_pruefen(db):  # noqa: F811
    a, b = _targets(type="timescaledb", params={"host": "x", "table": "m"})
    c = store.create_target({"name": "Kopie", "type": "postgres", "enabled": False, "params": {"host": "X", "table": "m"}})
    for x, y, why in ((a, a, "dieselbe"), (b, c, "dieselbe"), (a, 99, "nicht gefunden")):
        with pytest.raises(migrate.MigrationError, match=why):
            migrate.start(x, y)
    assert migrate.state() == {"status": "none"}


@pytest.mark.parametrize("v,kind,is_bool,want", [
    (1.0, None, True, True), (1.0, None, False, 1.0), (2.0, None, True, 2.0), (5, None, False, 5.0), (True, "num", False, 1.0),
    (0.0, "bool", False, False), (0.5, "bool", False, None), ("true", "bool", False, True), (3.0, "int", False, 3),
    (3.5, "int", False, None), ("1,5", "num", False, 1.5), ("an", "num", False, None), (1.5, "text", False, "1.5"),
    (False, "text", False, "false"), (float("nan"), None, False, None), ("x", None, True, "x")])
def test_convert(v, kind, is_bool, want):
    got = migrate._convert(v, kind, is_bool)
    assert got == want and type(got) is type(want)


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


def _tags_key(v):
    return json.dumps(json.loads(v) if isinstance(v, str) else v or {}, sort_keys=True)


def _rows(tgt):
    return sorted((tgt._ms(z), m, v, f, n, x, _tags_key(t), e) for z, m, v, f, n, x, t, e in
                  _sql(tgt, "SELECT zeit, measurement, verbindung, feld, wert_num, wert_text, tags, einheit FROM mig_werte"))


def _expected(recs):
    unit = {"P": "W", "T": "°C", "Text": "°C"}
    out = []
    for r in recs:
        tags = {k: v for k, v in r["tags"].items() if k not in ("connection", "unit")}
        for f, v in r["fields"].items():
            out.append((r["ts_ms"], r["measurement"], r["tags"]["connection"], f, None if isinstance(v, str) else float(v),
                        v if isinstance(v, str) else None, _tags_key(tags), unit.get(f)))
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
    monkeypatch.setattr(migrate_io.Io, "batch", 200)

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


# ------------------------------------------------------------------ jede Kombination
KINDS = {"influx2": ("influxdb", "DC_TEST_INFLUX", {}), "influx3": ("influxdb3", "DC_TEST_INFLUX3", {}),
         "sqlite": ("sqlite", None, {}), "timescale": ("timescaledb", "DC_TEST_TIMESCALE", {"table": "mig_ts"}),
         "timescale-spalten": ("timescaledb", "DC_TEST_TIMESCALE", {"table": "mig_tsw", "layout": LAYOUT_COLS}),
         "postgres-je": ("postgres", "DC_TEST_POSTGRES", {"split": SPLIT_MEAS, "prefix": "mig_r_"}),
         "postgres-spalten-je": ("postgres", "DC_TEST_POSTGRES", {"split": SPLIT_MEAS, "prefix": "mig_w_", "layout": LAYOUT_COLS}),
         "mariadb": ("mariadb", "DC_TEST_MARIADB", {"table": "mig_m"}),
         "mariadb-spalten": ("mariadb", "DC_TEST_MARIADB", {"table": "mig_mw", "layout": LAYOUT_COLS}),
         "mssql": ("mssql", "DC_TEST_MSSQL", {"table": "mig_s"}),
         "mssql-spalten": ("mssql", "DC_TEST_MSSQL", {"table": "mig_sw", "layout": LAYOUT_COLS})}


def _kind_params(kind, side):
    typ, env, extra = KINDS[kind]
    if not env:
        return typ, {"file": f"mig_{side}.db", "max_mb": 0}
    base = _env(env)
    if not base:
        pytest.skip(f"{env} nicht gesetzt")
    return typ, {**base, **extra}


def _wipe(typ, params):
    """Testdaten entfernen."""
    t = TARGET_TYPES[typ](params)
    if typ == "influxdb":
        with t._client() as c:
            for m in ("mig pv", "mig_alt", "mig_zwei", "Gelöscht"):
                c.delete_api().delete("1970-01-01T00:00:00Z", "2100-01-01T00:00:00Z", f'_measurement="{m}"',
                                      bucket=params["bucket"], org=params["org"])
    elif typ == "influxdb3":
        for m in ("mig pv", "mig_alt", "mig_zwei", "Gelöscht"):
            t._call("DELETE", "/api/v3/configure/table", params={"db": t._db, "table": m, "hard_delete_at": "now"})
    elif typ != "sqlite":
        names = [r[0] for r in _sql(t, f"SELECT table_name FROM information_schema.tables WHERE table_schema = {t.schema_sql}")]
        for n in names:
            if n.lower().startswith("mig_"):
                _sql(t, f"DROP TABLE {t.q(n)}", fetch=False)
    t.close()


def _all(io):
    """Alles, was in der Datenbank steht: {(ts, …Rohnamen)}: Wert}"""
    out, n = {}, 0
    a = int(time.time()) - 6 * 86400
    while a < time.time() + 60:
        for ts, *k, v, tags, _ in io.values(a, a + 86400):
            out[(ts, *k, tags)] = v
            n += 1
        a += 86400
    assert n == len(out), "doppelte Werte"
    return out


def _as(io, data):
    """Schlüssel so, wie io sie speichert; Ja/Nein als 1/0, Texte bleiben."""
    return {(k[0], io.key(*k[1:])): (v if isinstance(v, str) else round(float(v), 9)) for k, v in data.items()}


@pytest.mark.parametrize("dst", KINDS)
@pytest.mark.parametrize("src", KINDS)
def test_kombination(db, src, dst, monkeypatch):  # noqa: F811
    if src == dst and src != "sqlite":
        pytest.skip("gleiche Datenbank")
    (st, sp), (dt_, dp) = _kind_params(src, "a"), _kind_params(dst, "b")
    monkeypatch.setattr(migrate, "MAX_ROWS", 300)
    _wipe(st, sp)
    _wipe(dt_, dp)
    cid = store.create_connection({"name": "PV Süd", "type": "simulator", "measurement": "mig pv", "params": {}})
    for n, m in (("Leistung [W]", ""), ("An", ""), ("Status", ""), ("Zähler", "mig_zwei")):
        store.create_variable(cid, {"name": n, "params": {}, "measurement": m, "unit": "W" if m else ""})
    # Typ der laufenden Ja/Nein-Variable, wie ihn der Collector kennt
    monkeypatch.setattr(migrate_io.Names, "_live", lambda self: self.bools.add(("PV Süd", "An")))
    a, b = (store.create_target({"name": n, "type": t, "enabled": False, "params": p}) for n, t, p in (("A", st, sp), ("B", dt_, dp)))
    now = int(time.time()) - 600
    recs = []
    for i in range(120):
        ts = (now - (119 - i) * 3000) * 1000 + 123
        tag = {"connection": "PV Süd"}
        recs += [{"measurement": "mig pv", "tags": tag, "ts_ms": ts, "fields": {"Leistung [W]": i / 7, "An": i % 3 == 0}},
                 {"measurement": "mig_zwei", "tags": tag, "ts_ms": ts, "fields": {"Zähler": 1000.0 + i}, "unit": "W"},
                 {"measurement": "mig_alt", "tags": {"connection": "Gelöscht", "ort": "Keller, links"}, "ts_ms": ts,
                  "fields": {"t1": 20.0 + i}}]
        if i % 10 == 0:
            recs.append({"measurement": "mig pv", "tags": tag, "ts_ms": ts, "fields": {"Status": f'läuft "{i}"'}})
    n_all = sum(len(r["fields"]) for r in recs)
    names = migrate_io.Names()
    s, d = migrate_io.make(store.get_target(a), names), migrate_io.make(store.get_target(b), names)
    try:
        s.tgt.write(recs)
        # beide wurden schon parallel beschrieben. Eine gemeinsame Spaltentabelle kennt kein Measurement: Bei gelöschten
        # Verbindungen gilt deren Name, sie lassen sich im Ziel nicht wiedererkennen
        lost = getattr(s.tgt, "wide", False) and not s.tgt.split
        live = [r for r in recs if r["ts_ms"] > recs[-1]["ts_ms"] - 30 * 3000_000 and not (lost and r["measurement"] == "mig_alt")]
        d.tgt.write(live)
        s.close()
        have = _all(s)
        assert len(have) == n_all
        by_name = {(k[1], k[2], k[3]) for k in have if k[2] == "PV Süd"}
        assert by_name == {("mig pv", "PV Süd", "Leistung [W]"), ("mig pv", "PV Süd", "An"), ("mig pv", "PV Süd", "Status"),
                           ("mig_zwei", "PV Süd", "Zähler")}
        p = migrate.preview(a, b)
        assert p["values"] == n_all and abs(p["first"] - recs[0]["ts_ms"] / 1000) < 0.01
        migrate.start(a, b)
        r = _wait()
        n_live = sum(len(x["fields"]) for x in live)
        assert (r["status"], r["error"], r["warning"]) == ("done", None, None), r
        assert (r["read"], r["existing"], r["written"], r["rejected"]) == (n_all, n_live, n_all - n_live, 0), r
        assert _as(d, _all(d)) == _as(d, have)
        if d.merge and isinstance(d, migrate_io.SqlIo):   # je Zeitpunkt eine Zeile, nicht je Wert
            rows = sum(x[0] for t in d._tables() for x in d._rows(f"SELECT COUNT(*) FROM {d.tgt.q(t)}"))
            assert rows <= len(recs)
        migrate.start(a, b, full=True)
        r = _wait()
        assert (r["status"], r["written"], r["existing"]) == ("done", 0, n_all), r
        # die Quelle ist unverändert, und laufende Ja/Nein-Werte nimmt das Ziel weiter an
        assert _all(s) == have
        d.tgt.write([{"measurement": "mig pv", "tags": {"connection": "PV Süd"}, "ts_ms": (now + 5) * 1000, "fields": {"An": True}}])
        assert d.tgt.take_rejected()[0] == 0
    finally:
        s.close()
        d.close()
        _wipe(st, sp)
        _wipe(dt_, dp)


def test_interne_datenbank_zu_klein(db):  # noqa: F811
    a = store.create_target({"name": "A", "type": "sqlite", "enabled": False, "params": {"file": "a.db", "max_mb": 0}})
    b = store.create_target({"name": "B", "type": "sqlite", "enabled": False, "params": {"file": "b.db", "max_mb": 50}})
    t = TARGET_TYPES["sqlite"]({"file": "a.db", "max_mb": 0})
    now = int(time.time()) - 600
    t.write([{"measurement": "m", "tags": {"connection": "c"}, "ts_ms": (now - i) * 1000, "fields": {"x": 1.0}} for i in range(1000)])
    t.close()
    assert migrate.preview(a, b)["warnings"] == []
    old, migrate.SQLITE_ROW = migrate.SQLITE_ROW, 100_000
    try:
        assert "zu klein" in migrate.preview(a, b)["warnings"][0]
        migrate.start(a, b)
        st = _wait()
        assert st["status"] == "error" and "zu klein" in st["error"] and st["written"] == 0
    finally:
        migrate.SQLITE_ROW = old


def test_unpassender_typ_wird_gezaehlt(db):  # noqa: F811
    """InfluxDB legt den Typ eines Feldes fest: Nur die Werte, die nicht passen, bleiben zurück."""
    typ, params = _kind_params("influx2", "b")
    _wipe(typ, params)
    a = store.create_target({"name": "A", "type": "sqlite", "enabled": False, "params": {"file": "a.db", "max_mb": 0}})
    b = store.create_target({"name": "B", "type": typ, "enabled": False, "params": params})
    now = int(time.time()) - 600
    rec = lambda i, f: {"measurement": "mig_alt", "tags": {"connection": "c"}, "ts_ms": (now - i) * 1000, "fields": f}  # noqa: E731
    s, d = TARGET_TYPES["sqlite"]({"file": "a.db", "max_mb": 0}), TARGET_TYPES[typ](params)
    s.write([rec(i, {"x": "Text", "y": float(i)}) for i in range(1, 11)])
    d.write([rec(0, {"x": 1.0})])
    s.close()
    d.close()
    migrate.start(a, b)
    st = _wait()
    _wipe(typ, params)
    assert (st["status"], st["written"], st["rejected"]) == ("done", 10, 10) and "x" in st["warning"]
