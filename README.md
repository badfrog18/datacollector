# Datencollector

🇬🇧 **English** · 🇩🇪 [Deutsch](README.de.md)

[![Release](https://img.shields.io/github/v/release/badfrog18/datacollector?label=release)](https://github.com/badfrog18/datacollector/releases/latest)
[![Docker image](https://img.shields.io/github/actions/workflow/status/badfrog18/datacollector/docker.yml?branch=main&label=docker%20build)](https://github.com/badfrog18/datacollector/actions/workflows/docker.yml)
[![Windows build](https://img.shields.io/github/actions/workflow/status/badfrog18/datacollector/windows.yml?branch=main&label=windows%20build)](https://github.com/badfrog18/datacollector/actions/workflows/windows.yml)
[![ghcr.io](https://img.shields.io/badge/ghcr.io-badfrog18%2Fdatacollector-2496ED?logo=docker&logoColor=white)](https://github.com/badfrog18/datacollector/pkgs/container/datacollector)
[![License: MIT](https://img.shields.io/github/license/badfrog18/datacollector)](LICENSE)
![Platforms](https://img.shields.io/badge/platform-Docker%20%7C%20Unraid%20%7C%20Windows%20%7C%20Raspberry%20Pi-informational)
[![Docs](https://img.shields.io/badge/docs-wiki-blue)](https://badfrog18.github.io/datacollector/en/)

📖 **Documentation / wiki:** [badfrog18.github.io/datacollector](https://badfrog18.github.io/datacollector/en/) (English and German, also in [docs/en](docs/en/index.md)) – installation, every connection type with settings and troubleshooting, databases, meters, users, FAQ.

▶️ **Video:** [Datencollector introduction on YouTube](https://www.youtube.com/watch?v=XSsuayWTrSs) (in German).

**Read values from PLCs, inverters, wallboxes, meters and smart-home systems and write them to InfluxDB or SQL – set up entirely in the browser.**

Datencollector is a lightweight, plugin-based data logger with a web UI. Add a connection, tick the variables you want, press *Start* – values flow into one or more databases. Runs as a Docker container (Unraid, any amd64/arm64 host), as a native Windows app/service, or directly on a Raspberry Pi.

![Connections with live values](docs/img/connections.png)

## Highlights

- **25+ connection types** – Siemens S7 (S7CommPlus and PUT/GET), Modbus TCP/RTU with device templates (inverters, meters incl. Siemens SENTRON PAC, wallboxes, heat pumps), MQTT, OPC UA, BACnet/IP, EtherNet/IP (Allen-Bradley, Omron), KNX (incl. ETS project import), SNMP, Fronius, KEBA, go-e, evcc, Shelly, Tasmota, Home Assistant, IP-Symcon, Creality 3D printers (K1/K2), HTTP/JSON, smart-meter IR heads (SML/D0), AI-on-the-Edge water meters, SQL queries, calculated variables (formulas incl. `integral`/`delta`/`mean` for kWh from power) and a simulator.
- **Several databases at once** – a built-in **internal database (SQLite, no server needed, created on a fresh install)**, InfluxDB 2.x, InfluxDB 3.x (Core/Enterprise), Microsoft SQL Server, MariaDB/MySQL, PostgreSQL, TimescaleDB. Choose per connection where to write; SQL tables and columns are created automatically (one table per measurement if you like). Switching databases? [Copy the old values](https://badfrog18.github.io/datacollector/en/databases/#copying-old-values) from any database type into any other, without duplicates.
- **Never lose data** – per-database write threads with a disk buffer (up to 3 GB) while a database is down, *write on change only* with dead band and heartbeat, **record only if** a condition holds (e.g. printer is printing), and an optional **poll interval per variable** (power every second, meter readings hourly).
- **See outages** – optional **connection status** (1/0) per connection as a variable of its own, gaps in the history follow each variable's cycle, hanging devices and databases are reported within seconds, automatic reconnect.
- **Browse instead of typing addresses** – *Search variables* reads the PLC symbol table, the Modbus template, the MQTT topics, the KNX group addresses …
- **Built-in history viewer** – charts straight from the database with zoom, tooltips and CSV export, plus **saved views** for read-only users at `/ansicht`.
- **Utility meters** – electricity (import/export), water, gas and heat: consumption per hour/day/week/month/year as bars, readings table with a configurable reading date, automatic handling of counter overflow, meter replacement, zero readings and outliers.
- **Dashboard and app** – tiles with live values, gauges, sparklines, energy flow, consumption bars, state timeline, heatmap and plant image at `/dashboard`, installable on your phone as a PWA, or as a native **Android app** (no Google services) with QR pairing, home screen widget and alarm notifications – see the [wiki](https://badfrog18.github.io/datacollector/en/android/).
- **Consumption reports** – PDF/CSV per day, week, month or year, downloaded or sent on a schedule via e-mail, Telegram & co.
- **Unit per variable** (W, kWh, °C …) everywhere in the UI, in alarms, reports, SQL column / InfluxDB tag and Grafana; **retention and downsampling** per database (opt-in, preview and confirmation first).
- **Interfaces** – read-only REST API `/api/v1` with API tokens and OpenAPI docs (`/api-docs`), an **MCP server** at `/mcp` so AI assistants like Claude can query your data (overview of all variables with exact min/max and timestamps, with a write token also create connections and variables with address check, change or disable variables, reload the PLC symbol table, read and save dashboards), `/health` and Prometheus `/metrics`.
- **Users and roles** – Admin / Editor / Viewer, local accounts or Active Directory/LDAP with group mapping, audit log with XML/TXT export. Domain users get a maximum session time and are re-checked against the directory (blocked accounts lose session and API tokens).
- **Notifications and limit alarms** – e-mail, Pushover, Telegram, ntfy, Gotify, Discord or any Apprise URL when a connection or database fails, or when a value crosses a limit (with hysteresis, delay and time window), plus **anomaly detection**: the collector learns a daily profile per variable (median and spread, optional reference variable such as irradiation) and reports unusual curves or switching cycles.
- **Connection test and diagnostics** – step-by-step test (DNS → ping → port → protocol → test value) that explains what is wrong, plus a diagnostics page with read durations, write rates, buffer, database utilization, a persistent **log of errors and warnings** (XML/TXT export, adjustable retention), and a "database almost full" notification.
- **Configuration backup** – daily automatic backup, download, upload and one-click restore; optional separate folder (`BACKUP_DIR`) and an additional, AES-encrypted copy on SMB, S3 or WebDAV. Own device templates can be exported and imported as JSON.
- **Grafana dashboards** – ready to import for InfluxDB 2.x, PostgreSQL/TimescaleDB, MariaDB and MSSQL in [grafana/](grafana/README.md).
- **8 languages** – Deutsch, English, Français, Italiano, Español, Nederlands, Polski, Čeština; per user, defaults to the browser language. [Contributions welcome](#languages).
- **Secure by default** – login always required, CSRF protection, HTTPS option, secrets never shown or exported, container runs as non-root.

![Consumption per day](docs/img/consumption.png)

| History | Read-only viewer page |
|---|---|
| ![History](docs/img/history.png) | ![Viewer](docs/img/viewer.png) |

All supported devices with interface and test status are listed in **[GERAETE.md](GERAETE.md)** (German).

## Quick start

### Unraid

Search for **Datencollector** in *Community Applications* – or install the template manually:

```sh
mkdir -p /boot/config/plugins/dockerMan/templates-user
wget -O /boot/config/plugins/dockerMan/templates-user/my-Datencollector.xml \
  https://raw.githubusercontent.com/badfrog18/datacollector/main/unraid/datacollector.xml
```

Then *Docker → Add Container → Datencollector*, apply, and open `http://<unraid-ip>:8090`.

### Docker / Docker Compose

```sh
docker run -d --name datacollector --restart unless-stopped \
  -p 8090:8080 -v /opt/datacollector-data:/data \
  -e TZ=Europe/Berlin ghcr.io/badfrog18/datacollector:latest
```

Images for `amd64` and `arm64`. A compose example is in [docker-compose.yml](docker-compose.yml).

### Windows 10/11 and Windows Server

Download `Datencollector.exe` from the [latest release](https://github.com/badfrog18/datacollector/releases/latest) and double-click it – it opens in its own window and keeps running in the tray. From the tray menu it can install itself as a **Windows service** (also with a domain account or gMSA). Updates are installed with one click (checked against `SHA256SUMS.txt`).

### Raspberry Pi / Debian / Ubuntu (without Docker)

```sh
curl -fsSL https://raw.githubusercontent.com/badfrog18/datacollector/main/linux/install.sh | sudo bash
```

Installs a hardened systemd service; the web UI is on port 8090. Run the same command again to update.

### First start

The web UI is never reachable without login. On first start it asks for a **setup code**, which is printed in the log (line `ERSTEINRICHTUNG`) and stored in `EINRICHTUNGSCODE.txt` in the data folder. Enter it and create the first admin. The Windows window is logged in automatically.

Then: **Databases → + New database**, **+ New connection**, *Search variables*, *Test connection*, *Start*.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `TZ` | `Europe/Berlin` | Time zone |
| `HTTPS` | `0` | `1` = HTTPS with a self-signed certificate (or `TLS_CERT`/`TLS_KEY`) |
| `WEBUI_USER` / `WEBUI_PASSWORD` | – | Emergency admin, works even if the domain is unreachable. A changed or removed password also invalidates the old one at the next start. Leave empty if not needed |
| `SESSION_HOURS` | `12` | Session timeout |
| `BUFFER_MAX_MB` | `3072` | Disk buffer per database |
| `INTERNAL_DB` | `1` | `0` = do not create the internal SQLite database on a fresh install |
| `ALLOWED_HOSTS` | – | Accept only these host names |
| `UPDATE_CHECK` | `1` | `0` disables the GitHub version check |
| `PUID` / `PGID` | `99` / `100` | User the container runs as |
| `BACKUP_DIR` | `<data folder>/backups` | Folder for the configuration backups, e.g. `/backups` with its own volume |
| `BACKUP_PASSPHRASE` | – | Passphrase for encrypted backups on the additional backup destination (min. 12 characters, overrides the UI) |
| `MONITORING_TOKEN` | – | Bearer token for `/health?details=1` and `/metrics` |
| `HEALTHCHECK_STRICT` | `0` | `1` = Docker reports *unhealthy* when `/health` is `fail` |
| `FORWARDED_ALLOW_IPS` | – | Reverse-proxy IPs whose `X-Forwarded-*` headers are trusted |
| `LOG_LEVEL` | `INFO` | `DEBUG` for more detail |

## Languages

The UI language is chosen in the user menu (top right) or on the login page and is stored per user. Notifications have their own language setting; the Windows tray follows the Windows language.

Translations are plain JSON files in [`app/static/lang/`](app/static/lang): the key is the German source text, the value the translation. To add a language:

```sh
python tools/i18n_check.py --new sv     # creates sv.json with the English texts as a starting point
python tools/i18n_check.py              # reports missing texts and broken placeholders
```

Keep placeholders like `{0}` intact, set `_name` to the language's own name and open a pull request – the new language shows up in the selector automatically.

## Adding a connection type

Each file in `app/plugins/` is one connection type and is loaded automatically. The forms in the web UI are generated from `connection_fields` / `variable_fields`; implement `connect()`, `read()` and optionally `browse()`. See the example in [README.de.md](README.de.md#neuen-verbindungstyp-hinzufügen).

## Documentation

The detailed manual – every connection type, Modbus templates, S7/TIA Portal settings, KNX, BACnet, EtherNet/IP, formulas, SQL table layouts, alarms, diagnostics, dashboard, reports, retention, REST API, MCP setup for Claude, health/Prometheus, backup, Active Directory, Windows service, security notes – is in the **[wiki](https://badfrog18.github.io/datacollector/en/)** (English and German). The German [README.de.md](README.de.md) has the same content in one page.

## Security

Login is always required and roles are checked on every request. Passwords and tokens are never sent to the browser or included in exports; configuration backups do contain them and are admin-only (not even reachable with API tokens). API tokens are stored only as hashes and never have more rights than their user. See [Security](https://badfrog18.github.io/datacollector/en/security/) in the wiki. Please report vulnerabilities via a GitHub issue without details, and we'll get in touch.

## License

[MIT](LICENSE) © badfrog18. Third-party libraries: [THIRD_PARTY.md](THIRD_PARTY.md).
