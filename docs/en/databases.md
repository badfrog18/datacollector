# Databases

Tab **Databases → + New database**. You can create as many databases as you like; per connection you choose under *Write to* where data goes (nothing ticked = all active ones). Each database has its own writer thread and [buffer](writing.md#buffer-when-a-database-is-down) – if one fails, the others keep running.

## Internal database (SQLite)

The easy start without a database server: values are stored in a file in the data folder (default `messwerte.db` next to `collector.db`, in Docker in the `/data` volume). History, consumption, dashboard, reports, REST API/MCP and [retention](retention.md) work as with the other databases. Meant for small to medium installations; for many variables at one-second intervals over years, InfluxDB, PostgreSQL or SQL Server are the better choice.

* **Fresh install:** if there is neither a connection nor a database at the first start, the collector creates "Internal database" once (if you delete it, it does not come back). Set the environment variable `INTERNAL_DB=0` to skip this; with `INFLUX_URL` only InfluxDB is created, as before. Existing installations stay unchanged; add the internal database there with **+ New database**.
* **Factory values:** maximum size **1024 MB** (0 = unlimited), retention on: raw values 30 days, then 5-minute means, hourly means from 365 days, never delete by age. All changeable in the form.
* **Reserve:** the internal database keeps 1 GB free on the disk (5 % on small disks) because the configuration lives there too. Once the reserve is reached, new values replace the oldest ones, even with maximum size 0.
* **Maximum size reached:** the target deletes the oldest values until 10 % is free again (the last hour is kept) and logs it.
* **Format:** tables `serien` and `werte` (time in ms UTC), about 26 bytes per value (1.3 M values ≈ 34 MB). A value written again (same series, same time, e.g. from the buffer) replaces the old one.
* **File name:** a name inside the data folder only (extension `.db`, `.sqlite`, `.sqlite3`, not `collector.db`, no names reserved on Windows such as `nul`); each file can be used by one target only; the file is readable by the collector user only.
* Measurement values are **not** part of the [configuration backup](backup.md). Grafana: only via a SQLite plugin (e.g. `frser-sqlite-datasource`), no ready-made dashboards.

## InfluxDB 2.x

* **Measurement** = connection name (or your own, per connection or variable), **tag** `connection=<connection name>` plus your own tags, **field** = variable name, value × factor + offset.
* All numbers are written as float so there are no field type conflicts.
* **Write unit as tag "unit"** (off by default): writes the unit of the variable as tag `unit`. Note: an additional tag creates a new series for existing data.
* **Retention and downsampling** (off by default) – see [its own page](retention.md).
* Create the token in InfluxDB under *Load Data → API Tokens* (write access to the bucket is enough; read access for the history).
* **InfluxDB 1.8:** token as `user:password`, bucket as `database/autogen`, organisation empty.

Example query (Flux):

```
from(bucket: "Datacollector")
  |> range(start: -24h)
  |> filter(fn: (r) => r._measurement == "Fronius" and r._field == "P_PV")
```

<!-- AUTO:target:influxdb -->
**InfluxDB 2.x** – Measurement = connection name, tags = connection + own tags, fields = variables. InfluxDB 1.8: token as user:password, bucket as database/autogen, organisation empty.

*Database settings*

| Field | Default | Notes |
|---|---|---|
| URL (required) |  | e.g. http://192.168.178.60:8086 |
| Organisation |  |  |
| Bucket (required) |  |  |
| API-Token |  | 🔒 never shown or exported |
| Write unit as tag “unit” | `False` | Writes the variable's unit (W, kWh, °C …) as tag unit. Grafana then shows it in the name. Note: when switched on, existing series continue as a new series (different tag set). |
| Retention and downsampling | `False` | Combine old raw values into averages. Runs only after preview and confirmation. |
| Keep raw values (days) | `30` |  |
| Then downsample to | `1 min` | Average per interval; meters: maximum · Options: `1 min`, `5 min`, `15 min`, `1 h` |
| Hourly averages from (days, 0 = off) | `365` |  |
| Delete after (days, 0 = never) | `0` | Deletes all values of this target that are older |
<!-- /AUTO -->

## MSSQL, MariaDB, PostgreSQL

Two things are chosen in the database settings:

* **Tables:** *One table for all values* (name in the *Table* field, default `messwerte`) or *Own table per measurement*. Then the **Measurement / table** field of the connection or of individual variables decides the table, e.g. connection "Fronius" with measurement `pv` → table `pv`. Optionally with a prefix (`dc_` → `dc_pv`). Names are simplified: lower case, umlauts spelled out, special characters become `_` ("PV Anlage" → `pv_anlage`).
* **Format:** *Rows* (one row per value) or *Columns* (one row per timestamp, one column per variable – often easier in Excel/Grafana).

**Missing tables are created automatically**, in column format missing columns too, in row format the `einheit` (unit) column (via `ALTER TABLE … ADD` on the first write; without that permission writing continues without unit). Existing data is never changed or deleted – except with [retention and downsampling](retention.md) switched on and confirmed.

### Row format

| Column | Content |
|---|---|
| `id` | sequential number |
| `zeit` | timestamp in **UTC** (milliseconds) |
| `measurement` | as in InfluxDB |
| `verbindung` | connection name |
| `feld` | variable name (for structs/JSON e.g. `Motor.Status`) |
| `wert_num` | numeric value (bool as 0/1) |
| `wert_text` | text value if not a number |
| `tags` | further tags as JSON |
| `einheit` | [unit of the variable](writing.md#unit-per-variable), e.g. `kWh` (VARCHAR(16), empty if none) |

The column names are German and identical in every language, so queries keep working when the interface language changes.

### Column format

`id`, `zeit` (UTC), `verbindung`, `tags` and one column per variable. If a variable has the same name as a fixed column, it gets a `v_` prefix. The column type follows the first value (number or text).

```sql
-- latest value per field (PostgreSQL, row format)
SELECT DISTINCT ON (verbindung, feld) verbindung, feld, zeit, wert_num
FROM messwerte ORDER BY verbindung, feld, zeit DESC;

-- column format, table pv
SELECT zeit, leistung, energie_heute FROM pv ORDER BY zeit DESC LIMIT 10;
```

**Permissions:** `CREATE TABLE`, in column format `ALTER TABLE`, plus `INSERT` and `SELECT` (for the history). If you do not want to grant schema rights, create the tables yourself beforehand.

### Microsoft SQL Server

* *Authentication:* SQL Server login, Windows user (`COMPANY\user` + password) or **Windows (account of the program/service)** – then the collector logs in with the account it runs under (service account, gMSA or, with LocalSystem, the computer account `COMPANY\SERVER$`).
* Named instance via *instance name* (SQL Browser must be running) or directly with a port.
* Data is written via **bulk copy** (BCP, one batch per round trip instead of one row per round trip, much faster with many values). The `INSERT` permission is enough, the table's triggers and constraints apply as with a normal INSERT, the table is not locked. Rows over ~8 KB (e.g. very long tags) and empty texts go via INSERT. If the server rejects bulk copy, the collector writes that batch via INSERT, logs it once and tries BCP again after 10 minutes.

<!-- AUTO:target:mssql -->
**Microsoft SQL Server** – Row format (one row per value) or column format (one column per variable), in one table or one table per measurement. Missing tables/columns are created automatically.

*Database settings*

| Field | Default | Notes |
|---|---|---|
| Server (required) |  |  |
| Port | `1433` |  |
| Database (required) |  |  |
| User (for SQL login) |  |  |
| Password (for SQL login) |  | 🔒 never shown or exported |
| Instance name |  | Only for a named instance without fixed port |
| Login | `SQL Server login` | Windows: only if the collector runs on Windows. 'Account of the service' = integrated login without password. · Options: `SQL Server login`, `Windows (account of the program/service)`, `Windows user (DOMAIN\user)` |
| Tables | `One table for all values` | “Own table per measurement”: table name = measurement of the connection or variable (e.g. measurement “pv” → table pv). This way values can be spread over several tables. · Options: `One table for all values`, `Own table per measurement` |
| Table | `messwerte` | With “One table for all values”: its name. Created automatically if it does not exist. |
| Prefix for table names |  | Only with “Own table per measurement”, e.g. dc_ → dc_pv, dc_wallbox |
| Format | `Rows: one row per value` | Columns: one row per point in time, each variable its own column (new variables = new column, automatically). · Options: `Rows: one row per value`, `Columns: one column per variable` |
| Retention and downsampling | `False` | Combine old raw values into averages. Runs only after preview and confirmation. |
| Keep raw values (days) | `30` |  |
| Then downsample to | `1 min` | Average per interval; meters: maximum · Options: `1 min`, `5 min`, `15 min`, `1 h` |
| Hourly averages from (days, 0 = off) | `365` |  |
| Delete after (days, 0 = never) | `0` | Deletes all values of this target that are older |
<!-- /AUTO -->

### MariaDB / MySQL

<!-- AUTO:target:mariadb -->
**MariaDB / MySQL** – Row format (one row per value) or column format (one column per variable), in one table or one table per measurement. Missing tables/columns are created automatically.

*Database settings*

| Field | Default | Notes |
|---|---|---|
| Server (required) |  |  |
| Port | `3306` |  |
| Database (required) |  |  |
| Users (required) |  |  |
| Password |  | 🔒 never shown or exported |
| Tables | `One table for all values` | “Own table per measurement”: table name = measurement of the connection or variable (e.g. measurement “pv” → table pv). This way values can be spread over several tables. · Options: `One table for all values`, `Own table per measurement` |
| Table | `messwerte` | With “One table for all values”: its name. Created automatically if it does not exist. |
| Prefix for table names |  | Only with “Own table per measurement”, e.g. dc_ → dc_pv, dc_wallbox |
| Format | `Rows: one row per value` | Columns: one row per point in time, each variable its own column (new variables = new column, automatically). · Options: `Rows: one row per value`, `Columns: one column per variable` |
| Retention and downsampling | `False` | Combine old raw values into averages. Runs only after preview and confirmation. |
| Keep raw values (days) | `30` |  |
| Then downsample to | `1 min` | Average per interval; meters: maximum · Options: `1 min`, `5 min`, `15 min`, `1 h` |
| Hourly averages from (days, 0 = off) | `365` |  |
| Delete after (days, 0 = never) | `0` | Deletes all values of this target that are older |
<!-- /AUTO -->

### PostgreSQL

* *SSL* `verify-full` (with CA file) verifies certificate and server name.

<!-- AUTO:target:postgres -->
**PostgreSQL** – Row format (one row per value) or column format (one column per variable), in one table or one table per measurement. Missing tables/columns are created automatically.

*Database settings*

| Field | Default | Notes |
|---|---|---|
| Server (required) |  |  |
| Port | `5432` |  |
| Database (required) |  |  |
| Users (required) |  |  |
| Password |  | 🔒 never shown or exported |
| SSL | `prefer` | verify-full = verify certificate and server name (recommended) · Options: `disable`, `prefer`, `require`, `verify-ca`, `verify-full` |
| CA certificate (file) |  | PEM file in the data folder, only for verify-ca/verify-full with own CA |
| Tables | `One table for all values` | “Own table per measurement”: table name = measurement of the connection or variable (e.g. measurement “pv” → table pv). This way values can be spread over several tables. · Options: `One table for all values`, `Own table per measurement` |
| Table | `messwerte` | With “One table for all values”: its name. Created automatically if it does not exist. |
| Prefix for table names |  | Only with “Own table per measurement”, e.g. dc_ → dc_pv, dc_wallbox |
| Format | `Rows: one row per value` | Columns: one row per point in time, each variable its own column (new variables = new column, automatically). · Options: `Rows: one row per value`, `Columns: one column per variable` |
| Retention and downsampling | `False` | Combine old raw values into averages. Runs only after preview and confirmation. |
| Keep raw values (days) | `30` |  |
| Then downsample to | `1 min` | Average per interval; meters: maximum · Options: `1 min`, `5 min`, `15 min`, `1 h` |
| Hourly averages from (days, 0 = off) | `365` |  |
| Delete after (days, 0 = never) | `0` | Deletes all values of this target that are older |
<!-- /AUTO -->

## Database utilization

The [diagnostics page](diagnostics.md#diagnostics-page) and the Databases tab show the used storage, growth per day and an estimate of when the database is full, plus write load and write duration. Queried every 10 minutes from the system tables. If the permission is missing (e.g. an InfluxDB token with write access only), the display says so; writing continues.

* Limit: internal database = maximum size or free disk space; SQL Server = Express Edition (10 GB, 50 GB from SQL Server 2025) or the maximum file size. InfluxDB, PostgreSQL and MariaDB report only the size, InfluxDB 1.x nothing.
* "Database almost full" notification: see [Notifications](notifications.md).

## Grafana

All databases can be added to Grafana directly as a data source. For InfluxDB filter by `_measurement` and `connection`; for SQL query the tables as above.

Read queries to PostgreSQL, MSSQL and MariaDB are aborted after 30 s.

## History after a measurement change (SQL, row format)

History filters by measurement and uses the index (measurement, field, time). With "one table for all values", values under a **former measurement name** therefore no longer show up in history automatically (like InfluxDB). They stay retrievable via `measurement` in the [API](api.md) or the [MCP tools](mcp.md) (`list_stored_variables` shows what is stored).
