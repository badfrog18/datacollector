# Writing and buffer

## Write only on change

By default every value read is written. In the connection you can choose **Write: only on change**:

* **Deadband:** a value is only written once it differs from the last written value by *more* than this amount (e.g. `0.5` for 0.5 °C). `0` = every change.
* **Write at the latest after (s):** forced write even without a change (default 600 s) so charts have no gaps. `0` = never.
* Each variable can override this (e.g. meter readings always, temperatures only on change). The interface still shows every value read.

## Poll interval per variable

Field **Poll interval (s)** in the variable dialog, empty = same as the connection. This lets one connection read e.g. power every second and meter readings only hourly. Range 0.1 s to 7 days.

* For several variables use **Edit together …** (`0` = back to the connection interval).
* Plugins only receive the variables that are due in each cycle; variables due at the same time are read in one request.
* After a delay (slow device, reconnect) nothing is caught up; counting continues on the grid. After a connection failure the variables are read immediately after reconnecting.
* The variable list shows a custom interval under the name. It is also in the CSV (column `intervall_s`; if the column is missing the value stays unchanged), in the configuration export and in own device templates (`interval_s`). REST: `interval_s` on the variable endpoints; if omitted on update the stored value is kept.

## Record only if

Field **Record only if** on connection and variable (also in *Edit together*). The condition uses the [formula syntax](connections/formula.md), e.g. `status == "printing"` (Creality printer) or `[Fronius/PAC] > 50`.

* If it is not met or a value is missing, nothing is written to the database. Live values, alarms, meters and anomaly detection keep running; the variable list shows "not recorded: …".
* The variable's condition replaces the connection's (`1` = always). Empty = always record.
* After a pause the first value is written immediately, also with "only on change".
* CSV column `bedingung` (if the column is missing the value stays unchanged), device templates `write.condition`.

## Factor and offset

What is stored is `raw value × factor + offset`. Example: meter in Wh, wanted kWh → factor `0.001`. For structs/JSON the factor applies to every numeric field.

> Up to version 0.21 the factor was accidentally applied twice to single values when writing (the display was correct). This is fixed in 0.22.0; older data with factor ≠ 1 is scaled wrongly accordingly.

## Unit per variable

Field **Unit** in the variable dialog (with suggestions like W, kWh, °C), in bulk edit (`-` = clear) and as column `einheit` in CSV export/import. Shown in the variable list, history, dashboard, viewer page, diagnostics, reports and limit alarms (e.g. "PAC = 12 W (condition: < 50 W)").

* When adding from *Search variables* the unit is pre-filled where known: Modbus templates, KNX datapoint type (also ETS import), Home Assistant, SML/D0, BACnet.
* Meters take the unit of the variable (the former separate meter field was migrated automatically on update).
* The unit is only written to the database if wanted: SQL row format column `einheit`, InfluxDB tag `unit` (option on the target, off by default), see [Databases](databases.md).

## Record connection status

Checkbox **Record connection status** on the connection, for several at once via *Select multiple → Edit …*. Default: off. The collector creates the variable `Verbindungsstatus` (German for "connection status", you can rename it) and writes it to the same databases as the measured values:

| Value | Meaning |
|---|---|
| `1` | read |
| `0` | reading not possible, also while the collector is waiting to reconnect |
| no value | the connection or the collector was not running |

* **Reading a gap:** values are missing and the status is `0`: the device could not be read. Values are missing but the status is `1`: the connection is not the cause (e.g. record condition, a single address). After a database outage the status and the values arrive from the [buffer](#buffer-when-a-database-is-down).
* If only some of the variables deliver no value, the status stays `1`.
* The status is always written, regardless of *only on change* and *Record only if*: `1` with every successful read (at most once per second), `0` at the connection's interval, starting with the beginning of the failed attempt.
* The variable can be renamed and used like any other in [alarms](notifications.md#limit-alarms), dashboard tiles (e.g. status light), [formulas](connections/formula.md) and Grafana. Only name, unit, measurement and tags can be changed.
* Switching it off only disables the variable, so alarms and tiles are kept.
* The configuration export includes the option, CSV export and device templates do not.
* On long time ranges the history averages: a value between 0 and 1 means outages within that grid step.

## Buffer when a database is down

If a database fails, the collector buffers for exactly that database and writes everything once it is reachable again.

* After 30 s of downtime (or from 20,000 waiting values) the buffer moves to disk (`/data/puffer/`, on Windows in the data folder) and survives a restart.
* Size per database in tab **Databases → Buffer on failure**, default **3 GB** (≈ 24 million values). Example: 100 variables every second = 4.3 million values in 12 h ≈ 560 MB.
* **Reserve:** the disk keeps a reserve free (1 GB, 5 % on small disks) because the configuration lives there too. If the space does not fit the configured size, the oldest values are dropped first; fill level and warning then refer to the space actually available. The Databases tab shows the free space and a note if the configured size does not fit. Below twice the reserve the fault "Storage space in the data folder" is raised.
* **Shrinking:** when the buffer is empty the file gives its space back (30 GB in 4.5 s; also large empty files from older versions). While it is being written out it deliberately does not shrink.
* **Large installations:** startup no longer counts all records (200 M records/30 GB: 0.01 s instead of 18 s). When the buffer is full the oldest values are dropped in small steps. If the buffer cannot be written, the values stay in memory (up to 200,000 per database) and are saved again later.
* When the buffer is full, the oldest values are dropped. From the set fill level (default 80 %) a [notification](notifications.md) is sent.
* If an SQL database rejects individual values (e.g. a CHECK constraint, a column that is too short in a table you created yourself), only those records are dropped and shown as "dropped"; the rest is written. If nothing from a batch can be written (e.g. a mandatory column without a default), nothing is dropped: the data stays in the buffer and the error is shown. NaN and ±infinity are not written.

## Bulk changes and CSV

* **Several connections:** *Select multiple* → tick connections → **Start**, **Stop**, **Delete** or **Edit …** (interval, measurement, tags, write mode, target databases). Only filled-in fields are changed.
* **Several variables:** tick them on the left → **Enable**, **Disable**, **Delete** or **Edit together …** (factor, offset, measurement, tags, write mode, poll interval, record condition, data type …).
* **Export / import CSV:** variable list as CSV (`;`, opens in Excel). Existing names are updated, new ones created. Columns: `name`, `enabled`, `scale`, `offset`, `measurement`, `tags`, `schreiben`, `totzone`, `spaetestens_s`, `einheit`, `intervall_s`, `bedingung` and the parameters of the connection type. This also lets you copy variables between connections.
* The export puts an apostrophe in front of texts a spreadsheet would execute as a formula; the import removes it again. Your own scripts reading the CSV must take this into account.

## Backup

Tab **Backup**: *Export* saves the whole configuration as JSON (without passwords, tokens and HTTP headers), *Import* reads it back (e.g. from the Docker container into the Windows program). Enter passwords again afterwards.
