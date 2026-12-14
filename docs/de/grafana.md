# Grafana-Dashboards

Fertige Dashboards zum Importieren liegen im Repository unter [`grafana/`](https://github.com/badfrog18/datacollector/tree/main/grafana), je Zieldatenbank eine Datei auf Deutsch (`de/`) und Englisch (`en/`):

| Datei | Datenquelle in Grafana |
|---|---|
| `datacollector-influxdb.json` | InfluxDB 2.x, Abfragesprache **Flux** |
| `datacollector-postgres.json` | PostgreSQL |
| `datacollector-mariadb.json` | MySQL (für MariaDB und MySQL) |
| `datacollector-mssql.json` | Microsoft SQL Server |

**Importieren:** Grafana → Dashboards → Neu → Importieren → JSON-Datei hochladen, dann oben die **Datenquelle** wählen. Getestet mit Grafana 10.4 und 13.0.

**Inhalt:** letzter Wert je Variable, Verlauf, Verbrauch je Tag aus Zählerständen (Tagesgrenze in Ortszeit, Auswahl *Zeitzone*), letzte Werte inkl. Text und geschriebene Werte je Verbindung. Filter oben: Bucket bzw. Tabelle, Measurement, Verbindung, Variable, Zähler.

**Hinweise**

* SQL nur für das Tabellenformat **Zeilen** (Standard). Beim Format *Spalten* hat jede Variable eine eigene Spalte, dafür passt keine allgemeine Vorlage.
* MariaDB/MySQL rechnen Tage nur in Ortszeit, wenn die Zeitzonentabellen geladen sind (`mariadb-tzinfo-to-sql /usr/share/zoneinfo | mariadb -u root mysql`).
* Mit „nur bei Änderung schreiben“ kann *Letzter Wert* bei kurzem Zeitraum leer bleiben. Abhilfe: in der Verbindung *Spätestens schreiben nach (s)* setzen, z. B. 600.

Details: [grafana/README.md](https://github.com/badfrog18/datacollector/blob/main/grafana/README.md).
