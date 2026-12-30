#!/usr/bin/env python3
"""Erzeugt die importierbaren Grafana-Dashboards unter grafana/ (Deutsch und Englisch).

Je Zieldatenbank ein Dashboard, passend zum Schema aus app/targets.py:
  InfluxDB 2.x    Measurement, Tag „connection“ (+ eigene Tags), Feld = Variablenname   (Flux)
  PostgreSQL,     Tabellenformat „Zeilen“: zeit (UTC), measurement, verbindung, feld,
  MariaDB/MySQL,  wert_num, wert_text, tags                                         (SQL)
  MSSQL

Die Abfragen unterscheiden sich je SQL-Dialekt nur in wenigen Ausdrücken (Tagesgrenze in
Ortszeit, „einen Tag früher“), deshalb entstehen alle Dateien aus dieser einen Vorlage.

    python tools/gen_grafana.py          # Dateien schreiben
    python tools/gen_grafana.py --check  # nur prüfen (Exit 1, wenn etwas veraltet ist)
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "grafana"

T = {
    "de": {
        "title": "Datencollector",
        "ds": "Datenquelle", "bucket": "Bucket", "meas": "Measurement", "conn": "Verbindung", "field": "Variable",
        "meter": "Zähler", "tz": "Zeitzone", "table": "Tabelle",
        "row_now": "Aktuell", "row_hist": "Verlauf", "row_meter": "Zähler", "row_diag": "Zustand",
        "now": "Letzter Wert", "hist": "Verlauf", "day": "Verbrauch je Tag", "last": "Letzte Werte im Zeitraum",
        "count": "Geschriebene Werte je Verbindung",
        "c_time": "Zeit", "c_meas": "Measurement", "c_conn": "Verbindung", "c_field": "Variable", "c_val": "Wert", "c_text": "Text",
        "d_meter": "Zählerstände (z. B. kWh): Differenz der Tageshöchstwerte, Tagesgrenze in der gewählten Zeitzone.",
        "d_count": "Anzahl Schreibvorgänge pro Intervall. Lücken = keine Werte (Verbindung weg oder „nur bei Änderung“ ohne Änderung).",
        "d_last": "Jüngster Wert jeder Variable im gewählten Zeitraum, auch Text. Die Zeit zeigt, ob eine Variable veraltet ist.",
        "d_hist": "Zahlen und Ja/Nein (1/0). Treppenlinie, weil der Collector auf Wunsch nur bei Änderung schreibt.",
        "d_tz_sql": "Für Tagessummen. PostgreSQL/MariaDB: IANA-Name (Europe/Vienna), MSSQL: Windows-Name (W. Europe Standard Time).",
        "d_table": "Tabellenname aus den Datenbank-Einstellungen (Format „Zeilen“), bei „je Measurement“ inkl. Präfix.",
    },
    "en": {
        "title": "Data collector",
        "ds": "Data source", "bucket": "Bucket", "meas": "Measurement", "conn": "Connection", "field": "Variable",
        "meter": "Meter", "tz": "Time zone", "table": "Table",
        "row_now": "Current", "row_hist": "History", "row_meter": "Meters", "row_diag": "Health",
        "now": "Latest value", "hist": "History", "day": "Consumption per day", "last": "Latest values in range",
        "count": "Values written per connection",
        "c_time": "Time", "c_meas": "Measurement", "c_conn": "Connection", "c_field": "Variable", "c_val": "Value", "c_text": "Text",
        "d_meter": "Meter readings (e.g. kWh): difference of the daily maxima, day boundary in the selected time zone.",
        "d_count": "Write operations per interval. Gaps = no values (connection down, or 'only on change' without a change).",
        "d_last": "Latest value of each variable in the selected range, text included. The time shows whether a variable is stale.",
        "d_hist": "Numbers and yes/no (1/0). Step line, because the collector can write only on change.",
        "d_tz_sql": "For daily totals. PostgreSQL/MariaDB: IANA name (Europe/Vienna), MSSQL: Windows name (W. Europe Standard Time).",
        "d_table": "Table name from the database settings ('Rows' layout); with 'per measurement' including the prefix.",
    },
}

# ---------------------------------------------------------------- SQL-Dialekte
SQL = {
    "postgres": {
        "plugin": "grafana-postgresql-datasource", "label": "PostgreSQL", "tz": "Europe/Vienna",
        "day": "date_trunc('day', zeit AT TIME ZONE ${tz:sqlstring}) AT TIME ZONE ${tz:sqlstring}",
        "from_1d": "$__timeFrom()::timestamptz - INTERVAL '1 day'",
        # $__timeGroup bringt bei PostgreSQL seinen Alias mit und ist in GROUP BY ungültig
        "grp": "1",
    },
    "mariadb": {
        "plugin": "mysql", "label": "MariaDB/MySQL", "tz": "Europe/Vienna",
        # CONVERT_TZ liefert NULL, wenn die Zeitzonentabellen fehlen -> dann UTC-Tage
        "day": "COALESCE(CONVERT_TZ(DATE(CONVERT_TZ(zeit, '+00:00', ${tz:sqlstring})), ${tz:sqlstring}, '+00:00'), DATE(zeit))",
        "from_1d": "$__timeFrom() - INTERVAL 1 DAY",
        "grp": "1",
    },
    "mssql": {
        "plugin": "mssql", "label": "MSSQL", "tz": "W. Europe Standard Time",
        "day": "CAST(CAST(CAST(zeit AT TIME ZONE 'UTC' AT TIME ZONE ${tz:sqlstring} AS date) AS datetime2) "
               "AT TIME ZONE ${tz:sqlstring} AT TIME ZONE 'UTC' AS datetime2)",
        "from_1d": "DATEADD(day, -1, $__timeFrom())",
        "grp": "$__timeGroup(zeit, $__interval)",  # MSSQL kennt GROUP BY 1 nicht
    },
}

# Anzeigename „Verbindung · Variable Einheit“ (Spalte einheit seit v0.24, leer = ohne Einheit)
UNIT_METRIC = "CONCAT(verbindung, ' · ', feld, ' ', COALESCE(MAX(einheit), ''))"
SEL_SQL = ("measurement IN (${measurement}) AND verbindung IN (${verbindung})")


def sql_queries(d):
    # percentencode: lässt Buchstaben, Ziffern, _ und . stehen (mehr hat kein Tabellenname des Collectors), ein über den
    # Link untergeschobener Text ergibt nur einen Syntaxfehler. Einen eigenen Filter für Bezeichner hat Grafana nicht.
    t = "${tabelle:percentencode}"
    return {
        "measurement": f"SELECT DISTINCT measurement FROM {t} WHERE $__timeFilter(zeit)",
        "verbindung": f"SELECT DISTINCT verbindung FROM {t} WHERE $__timeFilter(zeit) AND measurement IN (${{measurement}})",
        "feld": f"SELECT DISTINCT feld FROM {t} WHERE $__timeFilter(zeit) AND {SEL_SQL} AND wert_num IS NOT NULL",
        "hist": (f"SELECT $__timeGroupAlias(zeit, $__interval), {UNIT_METRIC} AS metric, "
                 f"AVG(wert_num) AS value\nFROM {t}\nWHERE $__timeFilter(zeit) AND {SEL_SQL} AND feld IN (${{feld}}) "
                 f"AND wert_num IS NOT NULL\nGROUP BY {d['grp']}, verbindung, feld\nORDER BY 1"),
        # Tageshöchstwert minus Vortag; der Zusatztag vor dem Zeitraum liefert nur den Startwert
        "day": (f"SELECT time, metric, value FROM (\n"
                f"  SELECT tag AS time, CONCAT(verbindung, ' · ', feld, ' ', COALESCE(einheit, '')) AS metric,\n"
                f"    mx - LAG(mx) OVER (PARTITION BY verbindung, feld ORDER BY tag) AS value\n"
                f"  FROM (SELECT {d['day']} AS tag, verbindung, feld, MAX(wert_num) AS mx, MAX(einheit) AS einheit\n"
                f"        FROM {t}\n"
                f"        WHERE zeit >= {d['from_1d']} AND zeit <= $__timeTo() AND {SEL_SQL} AND feld IN (${{zaehler}})\n"
                f"        GROUP BY {d['day']}, verbindung, feld) d\n"
                f") x\nWHERE value IS NOT NULL\nORDER BY 1"),
        "last": (f"SELECT w.zeit AS time, w.measurement, w.verbindung, w.feld, w.wert_num, w.einheit, w.wert_text\n"
                 f"FROM {t} w\nJOIN (SELECT verbindung, feld, MAX(zeit) AS zeit FROM {t}\n"
                 f"      WHERE $__timeFilter(zeit) AND {SEL_SQL} GROUP BY verbindung, feld) l\n"
                 f"  ON w.verbindung = l.verbindung AND w.feld = l.feld AND w.zeit = l.zeit\n"
                 f"WHERE w.measurement IN (${{measurement}})\nORDER BY w.verbindung, w.feld"),
        "count": (f"SELECT $__timeGroupAlias(zeit, $__interval), verbindung AS metric, COUNT(*) AS value\n"
                  f"FROM {t}\nWHERE $__timeFilter(zeit) AND {SEL_SQL}\n"
                  f"GROUP BY {d['grp']}, verbindung\nORDER BY 1"),
    }


# ---------------------------------------------------------------- Flux (InfluxDB 2.x)
SEL_FLUX = ('  |> filter(fn: (r) => contains(value: r._measurement, set: ${measurement:json}))\n'
            '  |> filter(fn: (r) => contains(value: r.connection, set: ${connection:json}))\n')
NUM_FLUX = ('  |> filter(fn: (r) => types.isNumeric(v: r._value) or types.isType(v: r._value, type: "bool"))\n'
            '  |> toFloat()\n')


def flux_queries():
    b = 'from(bucket: ${bucket:doublequote})\n'
    rng = "  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)\n"
    fld = '  |> filter(fn: (r) => contains(value: r._field, set: ${field:json}))\n'
    return {
        "measurement": 'import "influxdata/influxdb/schema"\nschema.measurements(bucket: ${bucket:doublequote}, start: -30d)',
        # „exists r.connection“ zuerst: InfluxDB 2.7 panict („index out of range [0]“), wenn contains() mehrere
        # Measurements enthält und eines davon den Tag connection nicht hat (fremde Daten im selben Bucket).
        "connection": ('import "influxdata/influxdb/schema"\nschema.tagValues(bucket: ${bucket:doublequote}, tag: "connection", start: -30d,\n'
                       '  predicate: (r) => exists r.connection and contains(value: r._measurement, set: ${measurement:json}))'),
        "field": ('import "influxdata/influxdb/schema"\nschema.fieldKeys(bucket: ${bucket:doublequote}, start: -30d,\n'
                  '  predicate: (r) => contains(value: r._measurement, set: ${measurement:json})'
                  ' and contains(value: r.connection, set: ${connection:json}))'),
        "bucket": 'buckets()\n  |> filter(fn: (r) => r.name !~ /^_/)\n  |> rename(columns: {name: "_value"})\n  |> keep(columns: ["_value"])',
        "hist": ('import "types"\n' + b + rng + SEL_FLUX + fld + NUM_FLUX +
                 '  |> aggregateWindow(every: v.windowPeriod, fn: mean, createEmpty: false)\n'
                 '  |> keep(columns: ["_time", "_value", "_field", "connection", "unit"])'),
        "day": ('import "date"\nimport "timezone"\nimport "types"\noption location = timezone.location(name: ${tz:doublequote})\n' + b +
                '  |> range(start: date.sub(d: 1d, from: v.timeRangeStart), stop: v.timeRangeStop)\n' + SEL_FLUX +
                # doublequote statt json: Grafana 10.4 setzt einen Einzelwert bei :json ohne Anführungszeichen ein
                '  |> filter(fn: (r) => contains(value: r._field, set: [${zaehler:doublequote}]))\n' + NUM_FLUX +
                '  |> aggregateWindow(every: 1d, fn: max, createEmpty: false, timeSrc: "_start")\n'
                '  |> difference(nonNegative: true)\n'
                '  |> keep(columns: ["_time", "_value", "_field", "connection", "unit"])'),
        "last": (b + rng + SEL_FLUX +
                 '  |> last()\n  |> map(fn: (r) => ({r with _value: string(v: r._value)}))\n'
                 '  |> group()\n  |> keep(columns: ["_time", "_measurement", "connection", "_field", "_value", "unit"])\n'
                 '  |> sort(columns: ["connection", "_field"])'),
        "count": (b + rng + SEL_FLUX +
                  # erst je Zeile 1 setzen: Felder unterschiedlichen Typs lassen sich sonst nicht gruppieren
                  '  |> map(fn: (r) => ({_time: r._time, connection: r.connection, _value: 1}))\n'
                  '  |> group(columns: ["connection"])\n'
                  '  |> aggregateWindow(every: v.windowPeriod, fn: sum, createEmpty: false)'),
    }


# ---------------------------------------------------------------- Bausteine
def ds_ref(plugin):
    return {"type": plugin, "uid": "${DS}"}


def var_ds(plugin, tr):
    return {"name": "DS", "label": tr["ds"], "type": "datasource", "query": plugin, "current": {},
            "hide": 0, "refresh": 1, "regex": "", "options": []}


def var_query(name, label, plugin, query, multi=True, all_=True):
    v = {"name": name, "label": label, "type": "query", "datasource": ds_ref(plugin),
         "definition": query, "query": query,
         "refresh": 2, "sort": 1, "multi": multi, "includeAll": all_, "current": {}, "hide": 0,
         "regex": "", "options": []}
    if all_:
        v["current"] = {"selected": True, "text": ["All"], "value": ["$__all"]}
    return v


def var_text(name, label, value, desc=""):
    # skipUrlSync: der Text landet in der Abfrage und soll nicht über einen fremden Link kommen. Grafana 11.6 beachtet das
    # bei Textfeldern nicht, deshalb maskieren die Abfragen ihn zusätzlich
    return {"skipUrlSync": True, "name": name, "label": label, "type": "textbox", "query": value, "description": desc, "hide": 0,
            "current": {"selected": False, "text": value, "value": value},
            "options": [{"selected": True, "text": value, "value": value}]}


def target(plugin, query, sql, fmt="time_series", ref="A"):
    if sql:
        return {"refId": ref, "datasource": ds_ref(plugin), "editorMode": "code", "rawQuery": True,
                "rawSql": query, "format": fmt}
    return {"refId": ref, "datasource": ds_ref(plugin), "query": query}


def row(title, y, pid):
    return {"type": "row", "title": title, "collapsed": False, "id": pid, "panels": [],
            "gridPos": {"h": 1, "w": 24, "x": 0, "y": y}}


def flux_names():
    # Flux liefert _value mit Labels _field/connection(/unit) -> Anzeigename „Verbindung · Variable Einheit“.
    # Tag unit schreibt das Ziel nur mit „Einheit als Tag“; fehlt er, bleibt der Platzhalter leer.
    return "${__field.labels.connection} · ${__field.name} ${__field.labels.unit}"


def panels(plugin, q, sql, tr):
    name = None if sql else flux_names()
    ts_def = {"custom": {"drawStyle": "line", "lineInterpolation": "stepAfter", "lineWidth": 1, "fillOpacity": 8,
                         "showPoints": "never", "spanNulls": True},
              "unit": "short"}
    if name:
        ts_def["displayName"] = name
    pid = iter(range(1, 100))
    p = [
        row(tr["row_now"], 0, next(pid)),
        {"type": "stat", "title": tr["now"], "id": next(pid), "datasource": ds_ref(plugin),
         "gridPos": {"h": 5, "w": 24, "x": 0, "y": 1},
         "targets": [target(plugin, q["hist"], sql)],
         "fieldConfig": {"defaults": {**({"displayName": name} if name else {}), "unit": "short", "decimals": 2,
                                      "color": {"mode": "fixed", "fixedColor": "blue"}}, "overrides": []},
         "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                     "colorMode": "value", "graphMode": "area", "textMode": "value_and_name", "orientation": "auto",
                     "justifyMode": "auto", "wideLayout": True, "showPercentChange": False}},
        row(tr["row_hist"], 6, next(pid)),
        {"type": "timeseries", "title": tr["hist"], "description": tr["d_hist"], "id": next(pid),
         "datasource": ds_ref(plugin), "gridPos": {"h": 11, "w": 24, "x": 0, "y": 7},
         "targets": [target(plugin, q["hist"], sql)],
         "fieldConfig": {"defaults": ts_def, "overrides": []},
         "options": {"legend": {"displayMode": "table", "placement": "bottom", "calcs": ["lastNotNull", "min", "max", "mean"],
                                "showLegend": True},
                     "tooltip": {"mode": "multi", "sort": "desc"}}},
        row(tr["row_meter"], 18, next(pid)),
        {"type": "barchart", "title": tr["day"], "description": tr["d_meter"], "id": next(pid),
         "datasource": ds_ref(plugin), "gridPos": {"h": 9, "w": 24, "x": 0, "y": 19}, "interval": "1d",
         "targets": [target(plugin, q["day"], sql)],
         # Influx liefert je Zähler eine eigene Reihe -> über die Zeit zusammenführen (Balken nebeneinander)
         "transformations": [{"id": "joinByField", "options": {"byField": "Time", "mode": "outer"}}],
         "fieldConfig": {"defaults": {**({"displayName": name} if name else {}), "unit": "short", "decimals": 1,
                                      "custom": {"fillOpacity": 80, "lineWidth": 1}},
                         "overrides": [{"matcher": {"id": "byName", "options": "Time"},
                                        "properties": [{"id": "unit", "value": "time:YYYY-MM-DD"}]}]},
         "options": {"xField": "Time", "xTickLabelRotation": 0, "xTickLabelSpacing": 100, "groupWidth": 0.7,
                     "barWidth": 0.9, "stacking": "none", "showValue": "auto", "orientation": "auto",
                     "legend": {"displayMode": "table", "placement": "bottom", "calcs": ["sum", "mean"], "showLegend": True},
                     "tooltip": {"mode": "multi", "sort": "desc"}}},
        row(tr["row_diag"], 28, next(pid)),
        {"type": "table", "title": tr["last"], "description": tr["d_last"], "id": next(pid),
         "datasource": ds_ref(plugin), "gridPos": {"h": 10, "w": 14, "x": 0, "y": 29},
         "targets": [target(plugin, q["last"], sql, fmt="table")],
         "fieldConfig": {"defaults": {}, "overrides": []},
         "options": {"showHeader": True, "cellHeight": "sm"},
         "transformations": [{"id": "organize", "options": {
             "renameByName": ({"time": tr["c_time"], "measurement": tr["c_meas"], "verbindung": tr["c_conn"],
                               "feld": tr["c_field"], "wert_num": tr["c_val"], "wert_text": tr["c_text"]} if sql else
                              {"_time": tr["c_time"], "_measurement": tr["c_meas"], "connection": tr["c_conn"],
                               "_field": tr["c_field"], "_value": tr["c_val"]}),
             "indexByName": ({"time": 0, "measurement": 1, "verbindung": 2, "feld": 3, "wert_num": 4, "wert_text": 5} if sql else
                             {"_time": 0, "_measurement": 1, "connection": 2, "_field": 3, "_value": 4})}},
             *([] if sql else [{"id": "merge", "options": {}}])]},
        {"type": "timeseries", "title": tr["count"], "description": tr["d_count"], "id": next(pid),
         "datasource": ds_ref(plugin), "gridPos": {"h": 10, "w": 10, "x": 14, "y": 29},
         "targets": [target(plugin, q["count"], sql)],
         "fieldConfig": {"defaults": {**({"displayName": "${__field.labels.connection}"} if not sql else {}),
                                      "unit": "short", "decimals": 0,
                                      "custom": {"drawStyle": "bars", "fillOpacity": 60, "lineWidth": 1, "showPoints": "never"}},
                         "overrides": []},
         "options": {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                     "tooltip": {"mode": "multi", "sort": "desc"}}},
    ]
    return p


def dashboard(kind, lang):
    tr = T[lang]
    if kind == "influxdb":
        plugin, sql, label = "influxdb", False, "InfluxDB 2.x"
        q = flux_queries()
        vars_ = [var_ds(plugin, tr),
                 var_query("bucket", tr["bucket"], plugin, q["bucket"], multi=False, all_=False),
                 var_query("measurement", tr["meas"], plugin, q["measurement"]),
                 var_query("connection", tr["conn"], plugin, q["connection"]),
                 var_query("field", tr["field"], plugin, q["field"]),
                 var_query("zaehler", tr["meter"], plugin, q["field"], all_=False),
                 var_text("tz", tr["tz"], "Europe/Vienna", "IANA, z. B. Europe/Vienna" if lang == "de" else "IANA, e.g. Europe/Vienna")]
    else:
        d = SQL[kind]
        plugin, sql, label = d["plugin"], True, d["label"]
        q = sql_queries(d)
        vars_ = [var_ds(plugin, tr),
                 var_text("tabelle", tr["table"], "messwerte", tr["d_table"]),
                 var_query("measurement", tr["meas"], plugin, q["measurement"]),
                 var_query("verbindung", tr["conn"], plugin, q["verbindung"]),
                 var_query("feld", tr["field"], plugin, q["feld"]),
                 var_query("zaehler", tr["meter"], plugin, q["feld"], all_=False),
                 var_text("tz", tr["tz"], d["tz"], tr["d_tz_sql"])]
    return {
        "__requires": [{"type": "grafana", "id": "grafana", "name": "Grafana", "version": "10.0.0"},
                       {"type": "datasource", "id": plugin, "name": label, "version": ""}],
        "uid": f"datacollector-{kind}-{lang}",
        "title": f"{tr['title']} ({label})",
        "tags": ["datacollector", kind],
        "timezone": "browser",
        "schemaVersion": 39,
        "version": 1,
        "editable": True,
        "graphTooltip": 1,
        "refresh": "1m",
        "time": {"from": "now-24h", "to": "now"},
        "links": [{"title": "Datacollector", "type": "link", "url": "https://github.com/badfrog18/datacollector",
                   "targetBlank": True, "icon": "external link"}],
        "templating": {"list": vars_},
        "annotations": {"list": []},
        "panels": panels(plugin, q, sql, tr),
    }


def render() -> dict[Path, str]:
    files = {}
    for lang in T:
        for kind in ("influxdb", "postgres", "mariadb", "mssql"):
            files[OUT / lang / f"datacollector-{kind}.json"] = json.dumps(dashboard(kind, lang), ensure_ascii=False, indent=2) + "\n"
    return files


def main():
    check = "--check" in sys.argv
    stale = []
    for path, text in render().items():
        old = path.read_text(encoding="utf-8") if path.exists() else None
        if old != text:
            stale.append(path.relative_to(ROOT))
            if not check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
    if check and stale:
        print("Veraltet (python tools/gen_grafana.py ausführen):", *stale, sep="\n  ")
        sys.exit(1)
    print(("Geprüft" if check else "Geschrieben") + f": {len(render())} Dashboards, {len(stale)} geändert")


if __name__ == "__main__":
    main()
