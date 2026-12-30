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

## InfluxDB 3.x (Core and Enterprise)

A separate type next to "InfluxDB 2.x": URL with port **8181**, **database** and **API token** (there is no organisation or bucket). History, consumption, dashboard, reports, utilization, [REST API](api.md) and [MCP](mcp.md) work as with the other databases. Tested with InfluxDB 3 Core 3.12.4, Enterprise is untested. When switching, you can [copy the old values](#copying-old-values).

* **Data model:** table = measurement, tag `connection` plus your own tags, one column per variable. A variable must not be named `time`. If a variable changes its type (e.g. number to text), InfluxDB 3 rejects only that value, the others are written.
* **Limits of Core:** 5 databases, 2000 tables, 500 columns per table. Split a connection with more variables across several measurements; what does not fit is counted as discarded and reported.
* **Long time ranges with Core:** Core allows only 432 files per query (about 72 h). The collector queries longer ranges in sections and combines them. Measured with 173,000 rows over 60 days: 4 s for 1 variable, 9 s for 20.
* **Writing:** about 20,000 values/s measured. The server acknowledges each batch only after up to 1 s, so the diagnostics show a higher write load here than with other databases.
* **Retention:** only via *Keep values (days)* and only when the collector creates the database. [Downsampling](retention.md) is not possible because InfluxDB 3 cannot delete individual values.
* There are no ready-made Grafana dashboards yet (the existing ones use Flux). The `INFLUX_*` environment variables still create InfluxDB 2.x.

<!-- AUTO:target:influxdb3 -->
**InfluxDB 3.x (Core/Enterprise)** – Table = connection name, tags = connection + own tags, columns = variables. InfluxDB 3 Core allows at most 5 databases and 500 columns per table: split connections with more variables across several measurements.

*Database settings*

| Field | Default | Notes |
|---|---|---|
| URL (required) |  | e.g. http://192.168.178.60:8181 |
| Database (required) |  | Only letters, digits, _ and -. Created on the first write if it does not exist. |
| API-Token |  | 🔒 never shown or exported |
| Keep values (days, 0 = unlimited) | `0` | Only applies if the collector creates the database. InfluxDB 3 Core cannot change the retention period later. Downsampling old values is not possible with InfluxDB 3. |
| Write unit as tag “unit” | `False` | Writes the variable's unit (W, kWh, °C …) as tag unit. Grafana then shows it in the name. Note: when switched on, existing series continue as a new series (different tag set). |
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
* *SSL:* without `require` often only the login is encrypted, not the data. Only `verify-full` protects against an attacker posing as the server (with your own CA, set *CA certificate (file)*).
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
| SSL | `prefer` | prefer = encrypted as far as the server offers it by itself; require = encrypted only; verify-full = also check certificate and server name (recommended) · Options: `prefer`, `require`, `verify-full` |
| CA certificate (file) |  | PEM file in the data folder, only for verify-full with your own CA |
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

* *SSL* `verify-full` checks certificate and server name.
* Users with `sha256_password`, `mysql_clear_password` or PAM (`dialog`), e.g. with LDAP logins, transmit the password itself: the collector then only connects with `verify-full`. `mysql_native_password`, `caching_sha2_password` and `ed25519` work with any setting. However, only `verify-full` protects against a machine on the network posing as the database.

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
| SSL | `prefer` | prefer = encrypted as far as the server offers it by itself; require = encrypted only; verify-full = also check certificate and server name (recommended) · Options: `prefer`, `require`, `verify-full` |
| CA certificate (file) |  | PEM file in the data folder, only for verify-full with your own CA |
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
* If the server requests the password in clear text (`password`, `ldap`, `pam` or `radius` in `pg_hba.conf`), the collector only connects with `verify-ca` or `verify-full`. `scram-sha-256` and `md5` work with any setting.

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

### TimescaleDB

A separate type "TimescaleDB (PostgreSQL)" for PostgreSQL with the TimescaleDB extension (2.14 or newer, tested with 2.32.3 on PostgreSQL 18.7). Row and column layout, history, retention, REST API, MCP and the PostgreSQL [Grafana dashboards](grafana.md) work as with PostgreSQL.

* Tables are split into time sections (hypertable, without the `id` column) and older sections are compressed by the database in the background once a whole section is old enough.
* **Space:** 10–15 instead of 184 bytes per value measured (864,000 values, 40 variables, row layout); history is as fast or faster.
* **Docker image:** `timescale/timescaledb:latest-pg18`. The `-oss` edition cannot compress; the connection test points this out. The collector enables the extension in the database itself if the user is allowed to.
* **"must be preloaded":** if the server does not load the extension (e.g. the data folder was created with an image without TimescaleDB), the connection test names the cause and the command needed (`ALTER SYSTEM SET shared_preload_libraries = 'timescaledb';`, then restart the database container).
* **Existing tables** of type "PostgreSQL" that already contain values are not converted automatically. Either choose another table name or run once while writing is stopped (back up first, locks the table):

```sql
ALTER TABLE messwerte DROP COLUMN id;
SELECT create_hypertable('messwerte', 'zeit', chunk_time_interval => INTERVAL '7 days',
                         create_default_indexes => false, migrate_data => true);
```

<!-- AUTO:target:timescaledb -->
**TimescaleDB (PostgreSQL)** – PostgreSQL with the TimescaleDB extension: tables are split by time and older values are compressed automatically (much less storage). For PostgreSQL without the extension choose the type “PostgreSQL”.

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
| Compress after (days, 0 = off) | `7` | Compressed values stay readable as usual. A chunk is only compressed once all of its values are that old. |
| Chunk length (days) | `7` | Applies to new chunks. 7 suits most installations; with several thousand variables every second, 1 is better. |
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

## Copying old values

When you switch databases (e.g. from InfluxDB to TimescaleDB, or from the internal database to SQL Server), the collector copies the existing values. Source and target can be any database type on this page, SQL in row and column format. Only an admin can start and stop it.

1. Create the new database. The source must still be configured as well.
2. Tab **Databases** → select the **target** → card **Copy old values**.
3. Choose the **Source**, optionally **Values from** (empty = all), then **Preview**: number of values per connection and measurement, time range and warnings. The preview writes nothing.
4. **Start copying**. Progress and counts are shown in the same card.

* **Runs in the background**, the collector keeps writing. The source is only read.
* **What is copied:** everything the collector has written, including deleted or renamed variables. Other data in the same database is not. The most recent minute is left out; a later second run fetches new values.
* **No duplicates:** values that already exist are skipped, even if both databases are written in parallel. After **Stop**, a lost connection or a restart it continues at the same point. *Compare everything again* also re-checks periods already copied. On errors a section is tried up to 8 times, then the copy aborts with a message.
* **Unit:** taken from the source, otherwise from the variable's current setting.
* **Retention:** [downsampling](retention.md) of both databases pauses meanwhile. If the target has confirmed downsampling, it afterwards applies to the copied values too; values older than *Delete after* are not copied. TimescaleDB compresses finished chunks right away.
* **Boolean values** are stored as 1/0 in SQL databases. When copying to InfluxDB they become booleans again if the variable already exists as boolean in the target or is currently being read. Values whose data type does not fit the target are skipped, counted and explained.
* **Column format with one shared table** stores no measurement and only shortened names. The collector adds both from the configuration; for deleted connections the connection and column names are used.
* **Internal database as target:** if the maximum size is not sufficient, the copy does not start, because the oldest values would be deleted again.
* Measured 18,000 to 56,000 values/s, depending on the pair of databases.
* The state is also available via `GET /api/v1/migration` ([REST API](api.md)) and `get_migration` ([MCP](mcp.md)).

## Database utilization

The [diagnostics page](diagnostics.md#diagnostics-page) and the Databases tab show the used storage, growth per day and an estimate of when the database is full, plus write load and write duration. Queried every 10 minutes from the system tables. If the permission is missing (e.g. an InfluxDB token with write access only), the display says so; writing continues.

* Limit: internal database = maximum size or free disk space; SQL Server = Express Edition (10 GB, 50 GB from SQL Server 2025) or the maximum file size. InfluxDB, PostgreSQL, TimescaleDB and MariaDB report only the size (InfluxDB 3 without the newest values not yet written to files), InfluxDB 1.x nothing.
* "Database almost full" notification: see [Notifications](notifications.md).

## Grafana

All databases can be added to Grafana directly as a data source. For InfluxDB filter by `_measurement` and `connection`; for SQL query the tables as above.

Read queries to PostgreSQL, MSSQL and MariaDB are aborted after 30 s.

## History after a measurement change (SQL, row format)

History filters by measurement and uses the index (measurement, field, time). With "one table for all values", values under a **former measurement name** therefore no longer show up in history automatically (like InfluxDB). They stay retrievable via `measurement` in the [API](api.md) or the [MCP tools](mcp.md) (`list_stored_variables` shows what is stored).

On SQL Server, new tables in row layout get an index that answers history queries on its own. For existing tables see [Index for history](retention.md#index-for-history-sql-server-existing-tables).
