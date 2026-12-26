# Grafana-Dashboards

[Deutsch](#deutsch) · [English](#english)

![Dashboard](dashboard.jpg)

## Deutsch

Fertige Dashboards für die Daten, die der Datencollector schreibt. Je Zieldatenbank eine Datei, jeweils auf Deutsch (`de/`) und Englisch (`en/`):

| Datei | Datenquelle in Grafana | Abfragesprache |
|---|---|---|
| `datacollector-influxdb.json` | InfluxDB 2.x, Abfragesprache **Flux** | Flux |
| `datacollector-postgres.json` | PostgreSQL, TimescaleDB | SQL |
| `datacollector-mariadb.json` | MySQL (für MariaDB und MySQL) | SQL |
| `datacollector-mssql.json` | Microsoft SQL Server | SQL |

**Importieren:** Grafana → Dashboards → Neu → Importieren → JSON-Datei hochladen. Danach oben bei **Datenquelle** die passende Datenquelle wählen. Für InfluxDB 3.x gibt es noch kein Dashboard. Getestet mit Grafana 10.4 und 13.0, InfluxDB 2.7, PostgreSQL 16, MariaDB 11 und SQL Server 2022.

**Auswahl oben im Dashboard**

| Auswahl | Bedeutung |
|---|---|
| Bucket (Influx) / Tabelle (SQL) | Wie in den Datenbank-Einstellungen des Collectors. SQL: Standard `messwerte`, bei „je Measurement“ den Tabellennamen mit Präfix eintragen. |
| Measurement, Verbindung, Variable | Filter, mehrere wählbar. Die Listen kommen aus den Daten (Influx: letzte 30 Tage, SQL: gewählter Zeitraum). |
| Zähler | Zählerstände (z. B. kWh) für „Verbrauch je Tag“. |
| Zeitzone | Tagesgrenze für „Verbrauch je Tag“. Influx, PostgreSQL, MariaDB: `Europe/Vienna`. MSSQL: Windows-Name `W. Europe Standard Time`. |

**Inhalt:** letzter Wert je Variable, Verlauf (Treppenlinie, weil der Collector auf Wunsch nur bei Änderung schreibt), Verbrauch je Tag aus Zählerständen (Tageshöchstwert minus Vortag), letzte Werte inkl. Text mit Zeitpunkt sowie die Anzahl geschriebener Werte je Verbindung. Lücken dort zeigen Ausfälle.

**Hinweise**
- SQL: nur das Tabellenformat **Zeilen** (Standard). Beim Format **Spalten** hat jede Variable eine eigene Spalte, dafür passt keine allgemeine Vorlage. Beispiel für ein eigenes Panel: `SELECT zeit AS time, p_pv FROM messwerte WHERE $__timeFilter(zeit) AND verbindung = 'Fronius' ORDER BY 1`.
- MariaDB/MySQL rechnen Tage nur dann in Ortszeit, wenn die Zeitzonentabellen geladen sind (`mariadb-tzinfo-to-sql /usr/share/zoneinfo | mariadb -u root mysql`). Sonst gelten UTC-Tage.
- Mit „nur bei Änderung schreiben“ fehlen in ruhigen Zeiten Werte. Dann kann „Letzter Wert“ leer bleiben, wenn der Zeitraum zu kurz ist. Abhilfe: in der Verbindung „Spätestens schreiben nach (s)“ setzen, z. B. 600.
- Ja/Nein-Werte erscheinen im Verlauf als 1/0, Textwerte nur in der Tabelle.

Die JSON-Dateien werden mit `python tools/gen_grafana.py` aus einer Vorlage erzeugt. Änderungen bitte dort machen.

## English

Ready-made dashboards for the data the collector writes. One file per target database, in German (`de/`) and English (`en/`):

| File | Grafana data source | Query language |
|---|---|---|
| `datacollector-influxdb.json` | InfluxDB 2.x, query language **Flux** | Flux |
| `datacollector-postgres.json` | PostgreSQL, TimescaleDB | SQL |
| `datacollector-mariadb.json` | MySQL (for MariaDB and MySQL) | SQL |
| `datacollector-mssql.json` | Microsoft SQL Server | SQL |

**Import:** Grafana → Dashboards → New → Import → upload the JSON file. Then pick your data source in the **Data source** selector at the top. There is no dashboard for InfluxDB 3.x yet. Tested with Grafana 10.4 and 13.0, InfluxDB 2.7, PostgreSQL 16, MariaDB 11 and SQL Server 2022.

**Selectors at the top**

| Selector | Meaning |
|---|---|
| Bucket (Influx) / Table (SQL) | As in the collector's database settings. SQL: default `messwerte`; with "per measurement" enter the table name including the prefix. |
| Measurement, Connection, Variable | Filters, multi-select. The lists come from the data (Influx: last 30 days, SQL: selected range). |
| Meter | Meter readings (e.g. kWh) for "Consumption per day". |
| Time zone | Day boundary for "Consumption per day". Influx, PostgreSQL, MariaDB: `Europe/Vienna`. MSSQL: Windows name `W. Europe Standard Time`. |

**Panels:** latest value per variable, history (step line, because the collector can write only on change), consumption per day from meter readings (daily maximum minus the previous day), latest values including text with their time, and the number of values written per connection. Gaps there show outages.

**Notes**
- SQL: only the **Rows** table layout (default). In the **Columns** layout every variable has its own column, so no generic template fits. Example for your own panel: `SELECT zeit AS time, p_pv FROM messwerte WHERE $__timeFilter(zeit) AND verbindung = 'Fronius' ORDER BY 1`.
- MariaDB/MySQL use local days only if the time zone tables are loaded (`mariadb-tzinfo-to-sql /usr/share/zoneinfo | mariadb -u root mysql`). Otherwise days are UTC.
- With "write only on change", quiet periods have no values. "Latest value" may then stay empty if the range is too short. Fix: set "Write at the latest after (s)" on the connection, e.g. 600.
- Yes/no values show as 1/0 in the history, text values only in the table.

The JSON files are generated from one template with `python tools/gen_grafana.py`. Please make changes there.
