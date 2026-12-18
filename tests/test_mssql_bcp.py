"""MSSQL-Ziel: Schreiben per Bulk Copy (bulk_copy) mit Fallback auf executemany (Issue #59),
Festplatten-Puffer wird gebündelt im Schreib-Thread befüllt.

Der Vergleich BCP gegen INSERT mit echter Datenbank läuft nur mit DC_TEST_MSSQL (siehe test_retention.py).
"""
import datetime as dt
import json
import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import store, targets as T  # noqa: E402
from app.targets import LAYOUT_COLS, LAYOUT_ROWS, MssqlTarget  # noqa: E402

COLS = ["id", "zeit", "measurement", "verbindung", "feld", "wert_num", "wert_text", "tags", "einheit"]


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self._res = []

    def execute(self, sql, params=None):
        self.conn.log.append(("execute", sql, params))
        if "sys.columns" in sql:
            self.conn.colqueries += 1
            self._res = list(self.conn.sys_columns)
        else:
            self._res = []

    def executemany(self, sql, rows):
        self.conn.log.append(("executemany", sql, list(rows)))

    def fetchall(self):
        return self._res

    def close(self):
        pass


class FakeConn:
    def __init__(self, sys_columns, bcp_error=None, has_bcp=True):
        self.sys_columns = sys_columns
        self.bcp_error = bcp_error
        self.log = []
        self.colqueries = 0
        self.commits = 0
        self.closed = False
        if has_bcp:
            self.bulk_copy = self._bulk_copy

    def _bulk_copy(self, table, rows, column_ids=None, **kw):
        if self.bcp_error:
            raise self.bcp_error
        self.log.append(("bcp", table, list(rows), column_ids, kw))

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        pass

    def close(self):
        self.closed = True


def _target(conns, cols=COLS, layout=LAYOUT_ROWS):
    """MssqlTarget, dessen Verbindungen der Reihe nach aus conns kommen; Tabelle gilt als vorhanden."""
    tgt = MssqlTarget({"host": "x", "database": "d", "user": "u", "password": "p", "table": "messwerte",
                       "layout": layout})
    it = iter(conns)
    tgt._open = lambda: next(it)
    orig_conn = tgt._conn

    def conn():
        c = orig_conn()
        tgt._cols.setdefault("messwerte", {c.lower(): c for c in cols})
        return c
    tgt._conn = conn
    return tgt


def _rec(val, ts=1_766_000_000_123, unit="kW"):
    return {"measurement": "pv", "tags": {"connection": "Wechselrichter", "ort": "Dach"},
            "fields": {"P": val}, "ts_ms": ts, "unit": unit}


# admin-angelegte Tabelle: andere Reihenfolge, einheit am Ende per ALTER, Großschreibung
SYS_COLS = [("ID", 1), ("Feld", 2), ("zeit", 3), ("verbindung", 4), ("measurement", 5), ("tags", 6),
            ("wert_text", 7), ("wert_num", 8), ("einheit", 12)]


def test_column_ids_per_name_und_gecacht():
    c = FakeConn(SYS_COLS)
    tgt = _target([c])
    tgt.write([_rec(1.5)])
    tgt.write([_rec(2.5, ts=1_766_000_001_000)])
    bcps = [x for x in c.log if x[0] == "bcp"]
    assert len(bcps) == 2
    assert bcps[0][1] == "[messwerte]"
    # zeit, measurement, verbindung, feld, wert_num, wert_text, tags, einheit
    assert bcps[0][3] == [3, 5, 4, 2, 8, 7, 6, 12]
    assert c.colqueries == 1                      # je Tabelle gecacht
    assert not [x for x in c.log if x[0] == "executemany"]
    assert bcps[0][4]["tablock"] is False and bcps[0][4]["check_constraints"] and bcps[0][4]["fire_triggers"]
    row = bcps[0][2][0]
    assert row[0] == dt.datetime(2025, 12, 17, 19, 33, 20, 123000)   # UTC ohne tzinfo
    assert row[1:] == ("pv", "Wechselrichter", "P", 1.5, None, json.dumps({"ort": "Dach"}), "kW")
    assert c.commits == 2


def test_ohne_einheit_spalte_wird_einheit_weggelassen():
    c = FakeConn([x for x in SYS_COLS if x[0] != "einheit"])
    tgt = _target([c], cols=[x for x in COLS if x != "einheit"])
    tgt._no_unit.add(("messwerte", "einheit"))   # ALTER nicht erlaubt
    tgt.write([_rec(True)])
    bcp = [x for x in c.log if x[0] == "bcp"][0]
    assert bcp[3] == [3, 5, 4, 2, 8, 7, 6]
    assert bcp[2][0][4] == 1.0 and len(bcp[2][0]) == 7


def test_neue_spalte_laedt_ids_nach():
    c = FakeConn([x for x in SYS_COLS if x[0] != "einheit"])
    tgt = _target([c], cols=[x for x in COLS if x != "einheit"])
    tgt._no_unit.add(("messwerte", "einheit"))
    tgt.write([_rec(1)])
    # einheit kommt später dazu (ALTER) -> column_ids werden neu ermittelt
    tgt._no_unit.clear()
    tgt._cols["messwerte"]["einheit"] = "einheit"
    c.sys_columns = SYS_COLS
    tgt.write([_rec(2)])
    assert c.colqueries == 2
    assert [x for x in c.log if x[0] == "bcp"][-1][3][-1] == 12


def test_fallback_bei_bcp_fehler_einmal_loggen(caplog):
    err = Exception(4815, b"Received an invalid column length from the bcp client")
    conns = [FakeConn(SYS_COLS, bcp_error=err), FakeConn(SYS_COLS), FakeConn(SYS_COLS)]
    tgt = _target(conns)
    with caplog.at_level("WARNING"):
        tgt.write([_rec(1), _rec(2)])
    assert conns[0].closed and conns[0].commits == 0          # nichts halb committet
    em = [x for x in conns[1].log if x[0] == "executemany"]
    assert len(em) == 1 and len(em[0][2]) == 2 and conns[1].commits == 1
    assert "[zeit],[measurement]" in em[0][1]
    assert sum("Bulk Copy" in r.message for r in caplog.records) == 1
    # während der Pause kein BCP-Versuch, danach wieder
    tgt.write([_rec(3)])
    assert not [x for x in conns[1].log if x[0] == "bcp"]
    tgt._bcp_pause_until = 0
    tgt.write([_rec(4)])
    assert [x for x in conns[1].log if x[0] == "bcp"]


def test_fallback_ohne_bulk_copy():
    conns = [FakeConn(SYS_COLS, has_bcp=False), FakeConn(SYS_COLS, has_bcp=False)]
    tgt = _target(conns)
    tgt.write([_rec(1)])
    assert [x for x in conns[1].log if x[0] == "executemany"]


def test_fallback_wenn_spalte_fehlt():
    conns = [FakeConn([x for x in SYS_COLS if x[0] != "Feld"]), FakeConn(SYS_COLS)]
    tgt = _target(conns)
    tgt.write([_rec(1)])
    assert [x for x in conns[1].log if x[0] == "executemany"]


def test_verbindungsfehler_kein_fallback():
    err = Exception(20047, b"DB-Lib error message 20047, severity 9:\nDBPROCESS is dead or not enabled\n")
    conns = [FakeConn(SYS_COLS, bcp_error=err), FakeConn(SYS_COLS)]
    tgt = _target(conns)
    with pytest.raises(Exception, match="DBPROCESS"):
        tgt.write([_rec(1)])
    assert not conns[1].log      # nicht per INSERT nachgeschoben, der Worker puffert
    assert tgt._bcp_pause_until == 0


def test_spaltenformat_nutzt_bcp():
    wide_cols = {"zeit": 2, "verbindung": 3, "tags": 4, "p": 5}
    c = FakeConn([(k, v) for k, v in wide_cols.items()])
    tgt = _target([c], cols=["id", *wide_cols], layout=LAYOUT_COLS)
    tgt._text_cols["messwerte"] = {"verbindung", "tags"}
    tgt.write([_rec(7.0)])
    bcp = [x for x in c.log if x[0] == "bcp"][0]
    assert bcp[3] == [2, 3, 4, 5] and bcp[2][0][3] == 7.0


# ------------------------------------------------------- Festplatten-Puffer
@pytest.fixture()
def worker(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    store.db()

    class Slow(T.Target):
        type_id = "slow"
        def __init__(self, params):
            super().__init__(params)
            self.written = []
            self.fail = True
        def write(self, records):
            if self.fail:
                raise ConnectionError("weg")
            self.written.extend(records)
    monkeypatch.setitem(T.TARGET_TYPES, "slow", Slow)
    monkeypatch.setattr(T.TargetWorker, "_run", lambda self: None)   # Schreib-Thread von Hand (flush)
    w = T.TargetWorker({"id": 999, "name": "t", "type": "slow", "params": {}})
    yield w
    w.disk.close()
    if store._db is not None:
        store._db.close()
    store._db = None


def test_add_schreibt_nicht_auf_platte(worker):
    worker.disk.put([{"measurement": "m", "tags": {}, "fields": {"a": 0}, "ts_ms": 0}])
    calls = []
    orig = worker.disk.put
    worker.disk.put = lambda recs: calls.append(threading.current_thread().name) or orig(recs)
    ts = [threading.Thread(target=worker.add, args=([{"measurement": "m", "tags": {}, "fields": {"a": i},
                                                       "ts_ms": i}],)) for i in range(1, 51)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert calls == [] and len(worker.buffer) == 50 and worker._wake.is_set()
    # Schreib-Thread lagert gebündelt aus und schreibt in der richtigen Reihenfolge
    worker.target.fail = False
    worker.flush()
    assert len(calls) == 1
    vals = [r["fields"]["a"] for r in worker.target.written]
    assert vals[0] == 0 and sorted(vals[1:]) == list(range(1, 51)) and len(vals) == 51
    assert len(worker.disk) == 0 and not worker.buffer


def test_speicher_voll_lagert_im_schreib_thread_aus(worker, monkeypatch):
    monkeypatch.setattr(T, "MEM_MAX", 10)
    for i in range(15):
        worker.add([{"measurement": "m", "tags": {}, "fields": {"a": i}, "ts_ms": i}])
    assert len(worker.disk) == 0 and len(worker.buffer) == 15
    worker.flush()                       # Schreiben schlägt fehl -> auf die Platte
    assert len(worker.disk) == 15 and not worker.buffer
    monkeypatch.setattr(T, "MEM_HARD_MAX", 20)
    worker.add([{"measurement": "m", "tags": {}, "fields": {"a": i}, "ts_ms": i} for i in range(21)])
    assert len(worker.disk) == 36 and not worker.buffer   # Notbremse im aufrufenden Thread


def test_ausfall_weckt_schreib_thread_nicht_je_add(tmp_path, monkeypatch):
    """Ziel nicht erreichbar und Rückstand auf der Platte: add() darf nicht je Aufruf einen Schreibversuch
    (= neue Verbindung/Anmeldung) auslösen, es bleibt beim 2-s-Takt des Schreib-Threads."""
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    monkeypatch.setattr(T, "MEM_MAX", 10)
    calls = []

    class Down(T.Target):
        def write(self, records):
            calls.append(len(records))
            raise ConnectionError("refused")

    monkeypatch.setitem(T.TARGET_TYPES, "down", Down)
    w = T.TargetWorker({"id": 998, "name": "t", "type": "down", "params": {}})
    try:
        rec = {"measurement": "m", "tags": {}, "fields": {"a": 1.0}, "ts_ms": 1}
        end = time.time() + 1.0
        while time.time() < end:
            w.add([rec] * 5)
            time.sleep(0.005)
        assert w.fail_since
        assert len(calls) <= 3, f"{len(calls)} Schreibversuche in 1 s"
    finally:
        w.discard = True
        w.stop()
        w.thread.join(5)


# ------------------------------------------------------- echte Datenbank
def test_bcp_gleich_wie_insert_echt():
    base = os.environ.get("DC_TEST_MSSQL")
    if not base:
        pytest.skip("DC_TEST_MSSQL nicht gesetzt")
    base = json.loads(base)
    recs = [{"measurement": "pv", "tags": {"connection": "Wärmepumpe", "ort": "Küche"}, "ts_ms": 1_766_000_000_123,
             "fields": {"P": 1.25, "Status": "läuft ✓", "Ein": True, "Null": 0}, "unit": "kWh"},
            {"measurement": "pv", "tags": {"connection": "WR"}, "ts_ms": 1_766_000_000_999,
             "fields": {"P": -3e10, "Text": "x" * 1200}}]
    out = {}
    for mode in ("bcp", "insert"):
        tgt = MssqlTarget({**base, "table": f"bcp_{mode}", "layout": LAYOUT_ROWS})
        c = tgt._conn()
        cur = c.cursor()
        cur.execute(f"IF OBJECT_ID(N'bcp_{mode}', N'U') IS NOT NULL DROP TABLE [bcp_{mode}]")
        c.commit()
        if mode == "insert":
            tgt._bcp_pause_until = 1e12
        tgt.write(recs)
        c = tgt._conn()
        cur = c.cursor()
        cur.execute(f"SELECT zeit, measurement, verbindung, feld, wert_num, wert_text, tags, einheit FROM [bcp_{mode}] "
                    f"ORDER BY zeit, feld")
        out[mode] = cur.fetchall()
        cur.execute(f"DROP TABLE [bcp_{mode}]")
        c.commit()
        tgt.close()
    assert out["bcp"] == out["insert"] and len(out["bcp"]) == 6
    assert out["bcp"][0][0] == dt.datetime(2025, 12, 17, 19, 33, 20, 123000)


def test_notbremse_waehrend_speicher_flush_ohne_verlust(worker, monkeypatch):
    """Lagert add() per Notbremse aus, während der Schreib-Thread einen Speicherstapel schreibt, darf
    nichts doppelt geschrieben oder verloren gehen (Sicherheitsprüfung v0.28.2)."""
    monkeypatch.setattr(T, "MEM_HARD_MAX", 20)
    worker.target.fail = False
    for i in range(10):
        worker.add([{"measurement": "m", "tags": {}, "fields": {"a": i}, "ts_ms": i}])
    orig = worker.target.write

    def write(records):
        if not worker.disk or len(worker.disk) == 0:   # nur beim ersten (Speicher-)Stapel
            worker.add([{"measurement": "m", "tags": {}, "fields": {"a": i}, "ts_ms": i} for i in range(10, 31)])
        orig(records)
    worker.target.write = write
    worker.flush()
    vals = [r["fields"]["a"] for r in worker.target.written]
    assert sorted(vals) == list(range(31)) and len(vals) == 31
    assert vals[:10] == list(range(10))
    assert not worker.buffer and len(worker.disk) == 0 and worker._inflight == 0


def test_bcp_reservierter_tabellenname_echt():
    base = os.environ.get("DC_TEST_MSSQL")
    if not base:
        pytest.skip("DC_TEST_MSSQL nicht gesetzt")
    tgt = MssqlTarget({**json.loads(base), "table": "order", "layout": LAYOUT_ROWS})
    c = tgt._conn()
    cur = c.cursor()
    cur.execute("IF OBJECT_ID(N'[order]', N'U') IS NOT NULL DROP TABLE [order]")
    c.commit()
    tgt.write([_rec(1.0)])
    assert tgt._bcp_pause_until == 0          # BCP ohne Fallback
    c = tgt._conn()
    cur = c.cursor()
    cur.execute("SELECT COUNT(*) FROM [order]")
    assert cur.fetchone()[0] == 1
    cur.execute("DROP TABLE [order]")
    c.commit()
    tgt.close()


# ------------------------------------------------------- Werte, die die Datenbank ablehnt
def test_nan_unendlich_und_emoji_werden_entschaerft():
    c = FakeConn(SYS_COLS)
    tgt = _target([c])
    emo = "😀" * 600
    tgt.write([{"measurement": "pv", "tags": {"connection": "WR"}, "ts_ms": 1, "unit": "😀" * 10,
                "fields": {"nan": float("nan"), "inf": float("inf"), "big": 10 ** 400, "ok": 2, "txt": emo}}])
    rows = [x for x in c.log if x[0] == "bcp"][0][2]
    assert [r[3] for r in rows] == ["ok", "txt"]          # NaN/unendlich/zu groß: kein Wert
    txt = rows[1][5]
    assert len(txt.encode("utf-16-le")) // 2 <= 1000 and txt == "😀" * 500
    assert len(rows[0][7].encode("utf-16-le")) // 2 <= 16


def test_cut_nur_bei_mssql_in_utf16():
    from app.targets import PostgresTarget
    assert PostgresTarget._cut("😀" * 600, 1000) == "😀" * 600
    assert MssqlTarget._cut("a" + "😀" * 600, 1000) == "a" + "😀" * 499   # kein halbes Surrogatpaar
    assert MssqlTarget._cut("kurz", 1000) == "kurz"


BAD = [{"measurement": "pv", "tags": {"connection": "WR 😀"}, "ts_ms": 1_766_000_000_000, "unit": "kW",
        "fields": {"P": float("nan"), "Q": float("-inf"), "E": 10 ** 400, "U": 230.5, "Text": "😀" * 600,
                   "Feld😀" * 40: 1}},
       {"measurement": "pv", "tags": {"connection": "WR 😀"}, "ts_ms": 1_766_000_001_000,
        "fields": {"P": "nan", "U": 231.0}}]


@pytest.mark.parametrize("typ,env", [("mssql", "DC_TEST_MSSQL"), ("mariadb", "DC_TEST_MARIADB"),
                                     ("postgres", "DC_TEST_POSTGRES")])
@pytest.mark.parametrize("layout", [LAYOUT_ROWS, LAYOUT_COLS])
def test_abgelehnte_werte_blockieren_nicht_echt(typ, env, layout):
    base = os.environ.get(env)
    if not base:
        pytest.skip(f"{env} nicht gesetzt")
    tbl = "bad_rows" if layout == LAYOUT_ROWS else "bad_cols"
    tgt = T.TARGET_TYPES[typ]({**json.loads(base), "table": tbl, "layout": layout})
    c = tgt._conn()
    cur = c.cursor()
    cur.execute(f"DROP TABLE IF EXISTS {tgt.q(tbl)}")
    c.commit()
    try:
        tgt.write(BAD)                       # darf nicht werfen (sonst hinge der Puffer)
        c = tgt._conn()
        cur = c.cursor()
        if layout == LAYOUT_ROWS:
            cur.execute(f"SELECT feld, wert_num, wert_text FROM {tgt.q(tbl)} ORDER BY zeit, feld")
            got = cur.fetchall()
            assert {r[0] for r in got} >= {"U", "Text"} and not {"Q", "E"} & {r[0] for r in got}
            assert [r[1] for r in got if r[0] == "U"] == [230.5, 231.0]
        else:
            cur.execute(f"SELECT {tgt.q('u')} FROM {tgt.q(tbl)} ORDER BY zeit")
            assert [r[0] for r in cur.fetchall()] == [230.5, 231.0]
        c.rollback()
    finally:
        c = tgt._conn()
        cur = c.cursor()
        cur.execute(f"DROP TABLE IF EXISTS {tgt.q(tbl)}")
        c.commit()
        tgt.close()
