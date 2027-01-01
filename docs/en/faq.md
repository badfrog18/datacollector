# FAQ and troubleshooting

**I can no longer get into the interface (forgot password).**
See [emergency access](users.md#emergency-access-and-forgotten-password).

**Where do I find the setup code?**
In the log (line `ERSTEINRICHTUNG`) and in `EINRICHTUNGSCODE.txt` in the data folder.

**After the update the interface looks strange.**
Reload with Ctrl+F5 (browser cache).

**A connection shows "Warning".**
The connection is up, but some variables return nothing. Below the name you see which ones and why; they are red in the list.

**No data arrives in the database.**
Check the *Databases* box at the top right (errors, buffer). Check *Write to* in the connection. With *only on change* data is written only after a change or after *write at the latest*.

**The values in the database are off by the factor.**
Up to version 0.21 the factor was applied twice to single values. Fixed in 0.22.0; older data is scaled accordingly.

**Docker: device not reachable via UDP/multicast (KNX routing, KEBA).**
In the bridge network multicast and replies to fixed ports do not arrive. Use network type *host*, or tunneling (KNX).

**USB adapter not found in the container.**
Pass it through as a *device* (`/dev/serial/by-id/…`) and enter that path in the connection.

**Times in SQL are off by an hour.**
The column `zeit` is UTC. Convert to local time in your queries.

**Consumption bars show wrong day boundaries.**
Check the container's time zone `TZ`.

**I am switching databases. Can I take the old values with me?**
Yes, see [Copying old values](databases.md#copying-old-values).

**When did a variable have an error?**
**Diagnostics → Errors and warnings** shows it even after a restart, see [log](diagnostics.md#errors-and-warnings).

**There is a gap in the history. Was it the device or the database?**
Switch on [Record connection status](writing.md#record-connection-status) in the connection. A database outage is written later from the [buffer](writing.md#buffer-when-a-database-is-down). For the past, the [log](diagnostics.md#errors-and-warnings) helps.

**How many variables can the collector handle?**
Thousands; the limit is usually the device and the polling interval. Neighbouring Modbus registers and OPC UA nodes are read in batches.

**Where do I report bugs or wishes?**
As a [GitHub issue](https://github.com/badfrog18/datacollector/issues).
