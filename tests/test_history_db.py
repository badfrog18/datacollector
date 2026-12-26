"""Verlauf mit echten Spitzen (agg="stats") und gespeicherte Variablen (stored_fields) gegen echte Datenbanken.

Läuft nur mit Test-Datenbanken per Umgebungsvariable (siehe tests/test_retention.py), z. B.
  DC_TEST_INFLUX='{"url":"http://127.0.0.1:8086","org":"test","bucket":"dc","token":"..."}'
Achtung: löscht dort Measurement/Tabellen hq_*.
"""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.targets import LAYOUT_COLS, LAYOUT_ROWS, SPLIT_MEAS, SPLIT_ONE, TARGET_TYPES  # noqa: E402
sys.path.insert(0, os.path.dirname(__file__))
from test_retention import _cleanup, _env  # noqa: E402

DBS = [("influxdb", "DC_TEST_INFLUX", {}),
       ("postgres", "DC_TEST_POSTGRES", {"layout": LAYOUT_ROWS}),
       ("postgres", "DC_TEST_POSTGRES", {"layout": LAYOUT_COLS, "split": SPLIT_MEAS, "prefix": "hq_"}),
       ("timescaledb", "DC_TEST_TIMESCALE", {"layout": LAYOUT_ROWS}),
       ("timescaledb", "DC_TEST_TIMESCALE", {"layout": LAYOUT_COLS, "split": SPLIT_MEAS, "prefix": "hq_"}),
       ("mariadb", "DC_TEST_MARIADB", {"layout": LAYOUT_ROWS}),
       ("mariadb", "DC_TEST_MARIADB", {"layout": LAYOUT_COLS}),
       ("mssql", "DC_TEST_MSSQL", {"layout": LAYOUT_ROWS}),
       ("mssql", "DC_TEST_MSSQL", {"layout": LAYOUT_COLS, "split": SPLIT_MEAS, "prefix": "hq_"})]


@pytest.mark.parametrize("typ,env,extra", DBS, ids=[f"{d[0]}-{i}" for i, d in enumerate(DBS)])
def test_stats_and_stored(typ, env, extra):
    base = _env(env)
    if not base:
        pytest.skip(f"{env} nicht gesetzt")
    meas = "hq_wp"
    params = {**base, **({"split": SPLIT_ONE, "table": "hq_messwerte"} if typ != "influxdb" else {}), **extra}
    _cleanup(typ, params, meas)
    t0 = (int(time.time()) // 3600 - 5) * 3600
    recs = []
    for i in range(0, 7200, 10):                    # 2 h alle 10 s, eine kurze Spitze je Stunde
        v = 30.0 + (25.0 if i % 3600 == 600 else 0.0) - (10.0 if i % 3600 == 1200 else 0.0)
        recs.append({"measurement": meas, "tags": {"connection": "WP"}, "fields": {"Vorlauf": v, "Alt": 1.0,
                                                                                   "An": i % 20 == 0},
                     "ts_ms": (t0 + i) * 1000})
    recs.append({"measurement": meas, "tags": {"connection": "WP"}, "fields": {"Status": "Heizen"}, "ts_ms": t0 * 1000})
    recs.append({"measurement": meas, "tags": {"connection": "Andere"}, "fields": {"Fremd": 5.0}, "ts_ms": t0 * 1000})
    tgt = TARGET_TYPES[typ](params)
    try:
        tgt.write(recs)
        h = tgt.history(meas, "WP", ["Vorlauf"], t0, t0 + 7199, 3600, "stats")["Vorlauf"]
        assert [r[0] // 1000 for r in h] == [t0, t0 + 3600], h
        for ts, mean, lo, hi, n in h:
            assert n == 360 and lo == 20.0 and hi == 55.0 and abs(mean - (30 + 15 / 360)) < 1e-6, h
        # exakte Kennwerte mit Zeitpunkt (erstes Auftreten); Text-Feld fällt weg, Bool zählt als 0/1
        col = (lambda f: f) if typ == "influxdb" or not tgt.wide else tgt.col_for
        ex = tgt.extremes(meas, "WP", ["Vorlauf", "Status", "An"], t0, t0 + 7199)
        vl = ex["Vorlauf"]
        assert vl["n"] == 720 and vl["min"] == 20.0 and vl["max"] == 55.0, ex
        assert vl["max_ms"] // 1000 == t0 + 600 and vl["min_ms"] // 1000 == t0 + 1200, ex
        assert abs(vl["mean"] - (30 + 15 / 360)) < 1e-6 and "Status" not in ex
        if typ == "influxdb":
            assert ex["An"]["n"] == 720 and ex["An"]["max"] == 1.0 and abs(ex["An"]["mean"] - 0.5) < 1e-9
            # Bool/Text im Verlauf weiter wie bisher (Bool 0/1, Text ohne Wert)
            from app import targets as tmod
            tmod._SLOW_FIELDS.clear()
            hb = tgt.history(meas, "WP", ["An", "Status", "Vorlauf"], t0, t0 + 7199, 3600, "stats")
            slow = {k[3] for k in tmod._SLOW_FIELDS if k[2] == meas}
            assert slow == {"An", "Status"}, tmod._SLOW_FIELDS      # gemerkt: nächster Aufruf ohne Einzelversuche
            assert tgt.history(meas, "WP", ["An", "Status", "Vorlauf"], t0, t0 + 7199, 3600, "stats") == hb
            assert hb["Status"] == [] and hb["An"][0][3] == 1.0 and hb["Vorlauf"][0][3] == 55.0
            # zweite Serie (anderer Tag-Satz) wird je Raster zusammengeführt
            tgt.write([{"measurement": meas, "tags": {"connection": "WP", "unit": "C"}, "fields": {"Vorlauf": 99.0},
                        "ts_ms": (t0 + 5) * 1000}])
            h2 = tgt.history(meas, "WP", ["Vorlauf"], t0, t0 + 7199, 3600, "stats")["Vorlauf"]
            assert h2[0][4] == 361 and h2[0][3] == 99.0 and len(h2) == 2
            assert tgt.extremes(meas, "WP", ["Vorlauf"], t0, t0 + 7199)["Vorlauf"]["max"] == 99.0
            assert tgt.history(meas, "WP", ["Vorlauf"], t0, t0 + 7199, 3600, "max")["Vorlauf"][0][1] == 99.0
        # Mittel wie bisher unverändert
        m = tgt.history(meas, "WP", ["Vorlauf"], t0, t0 + 7199, 3600)["Vorlauf"]
        assert len(m) == 2 and len(m[1]) == 2 and abs(m[1][1] - h[1][1]) < 1e-9   # 2. Stunde: ohne 2. Serie
        st = tgt.stored_fields([meas], "WP", t0 - 60, t0 + 7200)
        by = {s["field"]: s for s in st}
        col = (lambda f: f) if typ == "influxdb" or not tgt.wide else tgt.col_for
        assert {col("Vorlauf"), col("Alt"), col("Status")} <= set(by), st
        assert col("Fremd") not in by                   # andere Verbindung
        assert all(s["measurement"] == meas for s in st)
        if typ != "influxdb":
            assert by[col("Vorlauf")]["count"] == 720 and by[col("Status")].get("text")
        if "last_ms" in by[col("Vorlauf")]:
            assert by[col("Vorlauf")]["last_ms"] // 1000 == t0 + 7190
        # gespeicherter Name direkt abfragbar (Spaltenformat: Spaltenname)
        assert sum(r[4] for r in tgt.history(meas, "WP", [col("Alt")], t0, t0 + 7199, 7200, "stats")[col("Alt")]) == 720
        # gibt es die Tabelle nicht: leere Liste statt Fehler (Spaltenformat in einer Tabelle kennt kein Measurement)
        if typ == "influxdb" or not tgt.wide or tgt.split:
            assert tgt.stored_fields(["hq_gibtsnicht"], "WP", t0, t0 + 10) == []
        # Sonderzeichen werden als Wert übergeben, nicht als Abfragetext
        assert tgt.stored_fields([meas], "W'P\" or 1=1 --${x}", t0, t0 + 7200) == []
    finally:
        tgt.close()
        _cleanup(typ, params, meas)
