# Connection test and diagnostics

## Test connection

The **Test connection** button (in the connection, in the "New connection" dialog and on the diagnostics page) checks step by step from inside the container or service and names the likely cause when something fails:

| Step | Checks | Typical errors |
|---|---|---|
| Resolve address (DNS) | host name → IP | unknown name, DNS in the Docker network |
| Ping | reachability | no route, other VLAN, firewall (some devices never answer ping – then only a hint) |
| Port (TCP) or serial port | port open / device present | *Connection refused* = port closed or service off, timeout = firewall |
| Protocol connection | login, protocol | wrong password, PUT/GET disabled, wrong unit ID |
| Test value | read the variables once | wrong addresses |

* The values from the form are tested, even if they are not saved yet.
* The **own source IP** is shown as well – useful for firewall rules and access lists in the device.
* UDP devices (SNMP, KEBA, KNX tunnelling) skip the port test.
* Ping works without root (unprivileged ICMP) or is skipped.
* Passwords and tokens in error messages are replaced by `***`.

**Docker note:** with *No route to host*, check whether the device is reachable from the server. With a custom network (macvlan/ipvlan, Unraid `br0`) the container cannot reach the server itself.

## Diagnostics page

Tab **Diagnostics** (admin and editor), refreshes every 5 s:

* **Connections:** status, read duration (last / avg / max of the last 60), poll interval, cycles, connected since, reconnects, variables with errors, test button. A read duration close to the interval is marked yellow.
* **Databases:** write and input rate (records/min, 5 min average), buffer fill level, dropped records, last write. If the buffer grows, the input rate is higher than the write rate.
* **Utilization:** per database used storage, growth per day, "full in …" estimate, write load and write duration, see [Databases](databases.md#database-utilization).
* **Errors and warnings:** the persistent log, see [below](#errors-and-warnings).
* **System:** version, uptime, runtime, free space in the data folder.

## Hanging connections and databases

If an answer does not arrive, the collector reports it within seconds in the UI, on the diagnostics page and in the log, even if the answer does arrive later.

| What | Counts as hanging after |
|---|---|
| reading from a device | 5 s, for slow devices three times the usual read time |
| first read after connecting | 30 s |
| loading the S7 symbol table | 60 s |
| writing to a database | 10 s, for slow ones five times the usual write time; new values are buffered |

## Errors and warnings

The log survives restarts and updates. It records which connection, variable or database had which error and when, plus warnings of the program and its starts. Columns: start, end (or *active*), level, source, variable, count, message.

* **Filter:** source, level (error, warning, info), search text in variable or message, *Active only*. *Show more* loads more entries (up to 1000 in the table).
* **Repetitions** make one entry with start, end and count; if the error returns within 10 minutes, the entry is continued. If the error text of a variable keeps changing, at most 5 new entries are created in 10 minutes, after that the last one keeps counting. If a whole connection fails, only the connection is logged, not every variable.
* **Export:** *Export XML* and *Export TXT* return all entries matching the filter, times in the browser's time zone. For scripts with an [API token](api.md): `GET /api/log/export?format=xml` (or `txt`).
* **Storage:** `log.db` next to `collector.db`, not part of the [backup](backup.md). Passwords and tokens in addresses are removed.
* Interfaces: `GET /api/v1/log` ([REST API](api.md)) and `get_log` ([MCP](mcp.md)).

### Log retention

Card **Log retention** (admins only). Whatever limit is reached first applies; the oldest entries are then deleted, errors that are still active stay.

| Setting | Default | Range |
|---|---|---|
| Keep errors and warnings (days) | 90 | 0–3650, 0 = no time limit |
| Maximum entries per kind (connections, databases, program) | 20000 | 1000–100000 |
| Keep audit log (days) | 0 (no time limit) | 0–3650 |
| Maximum entries in the audit log | 5000 | 1000–100000 |

A shorter retention deletes immediately and for good (after a confirmation). For scripts: `GET`/`PUT /api/log/settings`.

For external monitoring (Uptime Kuma, Prometheus, Docker HEALTHCHECK) there are [`/health` and `/metrics`](monitoring.md).
