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
* **Recent errors** per connection and database and **recent warnings** from the log.
* **System:** version, uptime, runtime, free space in the data folder.

For external monitoring (Uptime Kuma, Prometheus, Docker HEALTHCHECK) there are [`/health` and `/metrics`](monitoring.md).
