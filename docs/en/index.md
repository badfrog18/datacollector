# Datencollector – Wiki

Datencollector reads values from PLCs, inverters, wallboxes, meters and smart-home systems and writes them to one or more databases (internal SQLite database, InfluxDB 2.x and 3.x, Microsoft SQL Server, MariaDB/MySQL, PostgreSQL, TimescaleDB). Everything is set up in the browser: add a connection, tick the variables, start.

▶️ **Video:** [Datencollector introduction on YouTube](https://www.youtube.com/watch?v=XSsuayWTrSs) (in German)

![Connections with live values](../img/connections.png)

## Quick start

1. [Installation](installation.md) – Unraid, Docker, Windows or Raspberry Pi
2. [Getting started](getting-started.md) – first admin, database, first connection
3. [Connection types](connections/index.md) – settings, examples and troubleshooting per device

## Topics

| Topic | Contents |
|---|---|
| [Databases](databases.md) | InfluxDB and SQL, row and column layout, permissions, copying old values |
| [Writing and buffer](writing.md) | On change only, dead band, buffer during outages, bulk edits, CSV |
| [History and views](history.md) | Charts, zoom, CSV, saved views for viewers |
| [Android app](android.md) | Dashboard, widget and alarm notifications on your phone, pairing by QR code |
| [Dashboard and app](dashboard.md) | Tiles with live values, gauges, sparklines; installable as an app (PWA) |
| [Consumption reports](reports.md) | PDF/CSV per day, week, month, year – scheduled via e-mail/Telegram |
| [Retention and downsampling](retention.md) | Combine old raw values into averages, delete very old ones |
| [Meters](meters.md) | Electricity, water, gas, heat: consumption per day/month/year, meter replacement, overflow |
| [Users and login](users.md) | Roles, Active Directory, emergency access |
| [Grafana dashboards](grafana.md) | Ready-made dashboards for InfluxDB, PostgreSQL, MariaDB, MSSQL |
| [Notifications](notifications.md) | E-mail, Telegram, Pushover, ntfy … on failures, limit alarms and anomaly detection |
| [Connection test and diagnostics](diagnostics.md) | Step test DNS → port → protocol, read durations, write rates, log of errors and warnings |
| [Health check and Prometheus](monitoring.md) | `/health`, `/metrics`, Uptime Kuma, Docker HEALTHCHECK |
| [Configuration backup](backup.md) | Daily backup, restore, additionally to SMB, S3 or WebDAV |
| [REST API and tokens](api.md) | `/api/v1`, API tokens, OpenAPI docs at `/api-docs` |
| [AI assistants (MCP)](mcp.md) | Claude & co. query the collector directly (`/mcp`) |
| [Updates](updates.md) | Update check, one-click update on Windows |
| [Security](security.md) | HTTPS, permissions, passwords, hardening |
| [Languages](languages.md) | Language switch, contributing a translation |
| [FAQ and troubleshooting](faq.md) | Common questions and problems |
| [Development](development.md) | Writing a connection type, maintaining the wiki |

Which devices have been tested with real hardware is listed in the [device list](https://github.com/badfrog18/datacollector/blob/main/GERAETE.md) (German).
