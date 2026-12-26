# Retention and downsampling

Per database (tab **Databases**, admins only) old raw values can be combined into averages and very old values deleted. **Off by default** – nothing is changed without confirmation.

**Not with InfluxDB 3.x:** individual values cannot be deleted there. There is only *Keep values (days)* when the database is created, see [Databases](databases.md#influxdb-3x-core-and-enterprise).

**TimescaleDB:** downsampling also works in compressed sections. *Delete after* removes whole sections only, so single values stay up to one section length longer. The freed space shows up after autovacuum.

## Stages

| Setting | Default | Effect |
|---|---|---|
| Keep raw values (days) | `30` | all written values stay unchanged for this long |
| Then downsample to | `1 min` | average per 1/5/15 min or 1 h |
| Hourly averages from (days, 0 = off) | `365` | second stage: hourly averages |
| Delete after (days, 0 = never) | `0` | deletes all values of this target that are older |

* **Meter variables** get the **maximum** instead of the mean so consumption bars stay correct.
* Downsampled values go into the **same table or InfluxDB series** with the timestamp at the start of the interval. History, views, reports and [Grafana dashboards](grafana.md) keep working unchanged.
* **InfluxDB:** integer fields stay integers, bool/text = last value per interval. Deletion is limited to the measurement and `connection` tag – data of other programs in the same bucket stays. The token needs write access (delete is part of it).
* **SQL row format:** text rows stay unchanged, bool (1/0) becomes a ratio, the `einheit` (unit) column is kept. **Column format:** text columns = one value per interval.

## Preview and confirmation

1. Save the settings on the target.
2. **Preview**: oldest value and affected values per stage.
3. **Confirm** – only then does downsampling run.

Every change to days/interval or to the location of the data (server, database, bucket, table, format) needs a new confirmation. Confirming and manual runs are recorded in the audit log.

## Operation and safety

* Runs hourly in the background, at most 10 min at a time; everything is re-checked weekly (e.g. buffer data written late).
* **SQL:** reading, deleting and inserting a 6-hour slice happens in one transaction.
* **InfluxDB:** downsampled values are written to disk as a journal before deleting (`<buffer>/verdichtung_<id>.json`) and written again after a crash.
* Errors are shown on the target and reported via [notifications](notifications.md).

!!! warning "Not reversible"
    Downsampled and deleted raw values cannot be restored. Back up the database first if you still need the raw data.

## Index on `zeit` (SQL, existing tables)

New tables automatically get an index on `zeit`, so downsampling and deleting do not read the whole table for every section. **Existing tables** do not get it automatically. Create it once; on large tables this takes a while, best outside peak hours:

* PostgreSQL: `CREATE INDEX IF NOT EXISTS "iz_<table>" ON "<table>" (zeit);`
* MariaDB: `` CREATE INDEX iz_zeit ON `<table>` (zeit); ``
* SQL Server: `CREATE INDEX [iz_<table>] ON [<table>] (zeit);`

MSSQL writes downsampled values via Bulk Copy; if that fails, the section is rolled back and written with INSERT.

## Index for history (SQL Server, existing tables)

New tables in row layout automatically get an index that answers history queries on its own (measured with 7 M rows: 0.05 instead of 0.9 s, about 17 % more space). **Existing tables** are not changed. Run once outside peak hours; on large tables this takes a while and blocks writing meanwhile, the collector buffers during that time:

```sql
CREATE INDEX [ix_messwerte_feld_zeit] ON [messwerte] (measurement, feld, zeit)
INCLUDE (verbindung, wert_num) WITH (DROP_EXISTING = ON);
```
