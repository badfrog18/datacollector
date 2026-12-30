# SNMP

Tested on real hardware with a UniFi UDM Pro SE.

* v1, v2c (community) and v3 (user, SHA/SHA-256/SHA-512/MD5, AES/DES).
* Variable = **OID**, numbers only (names such as `sysUpTime.0` are rejected), e.g. `1.3.6.1.2.1.1.3.0` (uptime), `1.3.6.1.2.1.2.2.1.10.1` (bytes received port 1), UPS: `1.3.6.1.2.1.33.1.2.4.0` (battery charge %).
* **Search variables** ("detected measurements") shows only useful values, grouped:
  * **System:** uptime, name; on Linux devices (UniFi, NAS, Pi) system load, CPU idle, RAM.
  * **Ports** with names (e.g. "eth8 (WAN)"), connected ones first: received/sent as **data rate in bit/s**, status, speed, errors.
  * **CPU, memory, disks**, **temperatures**, **UPS** (charge, runtime left, load), **Synology**.
  * "All OIDs from start OID" lists the raw tree (max. 3000).
* **Evaluation "Change per second"** turns a counter into a rate (bytes/s; with factor 8 bit/s). Overflow is compensated; after a device reboot one value is skipped.

**What is it good for?** Internet usage over the day, port outages, temperature and load of NAS and router, UPS battery health – all in the same history as your energy data, with [notifications](../notifications.md) on faults.

## Settings

<!-- AUTO:conn:snmp -->
**SNMP** – SNMP v1/v2c/v3 – e.g. UPS (battery level, load), switches (traffic counters), NAS, printers. Search variables walks the OID tree from the start OID.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| IP address (required) |  |  |
| Port | `161` |  |
| Version | `v2c` | Options: `v1`, `v2c`, `v3` |
| Community (v1/v2c) | `public` | 🔒 never shown or exported |
| User (v3) |  |  |
| Authentication (v3) | `SHA` | Options: `none`, `MD5`, `SHA`, `SHA-256`, `SHA-512` |
| Auth password (v3) |  | 🔒 never shown or exported |
| Encryption (v3) | `AES-128` | Options: `none`, `DES`, `AES-128`, `AES-256` |
| Priv password (v3) |  | 🔒 never shown or exported |
| Search | `Detected values (recommended)` | Recommended: detects ports (with names), data rates, CPU, RAM, storage, temperatures, UPS values. 'All OIDs from start OID' lists the OID tree from the start OID (without routing/ARP/connection tables). · Options: `Detected values (recommended)`, `All OIDs from start OID` |
| Start OID ('All OIDs' only) | `1.3.6.1.2.1` | 1.3.6.1.2.1 = standard MIB, 1.3.6.1.4.1 = vendor area, 1.3.6.1.2.1.33 = UPS MIB |
| Timeout (s) | `2` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| OID (required) |  | e.g. 1.3.6.1.2.1.1.3.0 (uptime) or 1.3.6.1.2.1.2.2.1.10.1 (ifInOctets port 1) |
| Data type | `auto` | Options: `auto`, `number`, `text` |
| Evaluation | `Value` | 'Change per second' for counters (e.g. ifHCInOctets): gives bytes/s, with factor 8 bit/s. Counter overflow and device restarts are detected. · Options: `Value`, `Change per second` |
<!-- /AUTO -->

## Troubleshooting

| Message / behaviour | Cause and fix |
|---|---|
| Timeout | SNMP not enabled on the device, wrong community/user or firewall (UDP 161). |
| noSuchObject | OID does not exist on the device → *Search variables*. |
| Rate jumps after reboot | Normal: one value is skipped, then it is correct again. |
