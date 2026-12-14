# Grafana dashboards

Ready-made dashboards to import are in the repository under [`grafana/`](https://github.com/badfrog18/datacollector/tree/main/grafana), one file per target database, in German (`de/`) and English (`en/`):

| File | Grafana data source |
|---|---|
| `datacollector-influxdb.json` | InfluxDB 2.x, query language **Flux** |
| `datacollector-postgres.json` | PostgreSQL |
| `datacollector-mariadb.json` | MySQL (for MariaDB and MySQL) |
| `datacollector-mssql.json` | Microsoft SQL Server |

**Import:** Grafana → Dashboards → New → Import → upload the JSON file, then pick the **data source** at the top. Tested with Grafana 10.4 and 13.0.

**Content:** last value per variable, history, consumption per day from meter readings (day boundary in local time, selector *Time zone*), last values including text, and written values per connection. Filters at the top: bucket or table, measurement, connection, variable, meter.

**Notes**

* SQL only for the table format **rows** (default). With the *columns* format each variable has its own column, no generic template fits that.
* MariaDB/MySQL use local-time days only if the time zone tables are loaded (`mariadb-tzinfo-to-sql /usr/share/zoneinfo | mariadb -u root mysql`).
* With "write on change only", *Last value* can stay empty for short ranges. Fix: set *Write at the latest after (s)* in the connection, e.g. 600.

Details: [grafana/README.md](https://github.com/badfrog18/datacollector/blob/main/grafana/README.md).
