"""Grafana-Dashboards unter grafana/ sind aktuell (aus tools/gen_grafana.py erzeugt) und gültiges JSON.

Ausführen:  python -m pytest tests
"""
import json
import os
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))

import gen_grafana  # noqa: E402


def test_dashboards_aktuell():
    for path, text in gen_grafana.render().items():
        assert path.exists(), f"{path} fehlt: python tools/gen_grafana.py"
        assert path.read_text(encoding="utf-8") == text, f"{path} veraltet: python tools/gen_grafana.py"


def test_dashboards_gueltig():
    for path in gen_grafana.render():
        d = json.loads(path.read_text(encoding="utf-8"))
        names = {v["name"] for v in d["templating"]["list"]}
        assert "DS" in names
        for p in d["panels"]:
            for t in p.get("targets", []):
                q = t.get("query") or t.get("rawSql")
                assert q, p["title"]
                # jede verwendete Dashboard-Variable muss es geben
                for var in ("measurement", "connection", "verbindung", "field", "feld", "zaehler", "tabelle", "bucket", "tz"):
                    if "${" + var in q:
                        assert var in names, (path.name, p["title"], var)


def test_flux_umgeht_influx_panic():
    # InfluxDB 2.7 panict bei schema.tagValues mit contains() über mehrere Measurements, wenn eines den Tag
    # connection nicht hat. exists r.connection im Prädikat verhindert das.
    q = gen_grafana.flux_queries()
    assert "exists r.connection and contains(" in q["connection"]
    # Grafana 10.4 setzt einen Einzelwert bei :json ohne Anführungszeichen ein
    assert "${zaehler:json}" not in q["day"] and "[${zaehler:doublequote}]" in q["day"]


if __name__ == "__main__":
    test_dashboards_aktuell()
    test_dashboards_gueltig()
    test_flux_umgeht_influx_panic()
    print("ok")
