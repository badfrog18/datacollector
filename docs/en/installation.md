# Installation

Datencollector runs in four ways. The web UI is the same everywhere.

| Platform | When | Port |
|---|---|---|
| Unraid (Docker) | home server with Unraid | 8090 |
| Docker / Docker Compose | any Linux host, NAS, amd64 or arm64 | 8090 |
| Windows 10/11, Windows Server | without Docker, own window or Windows service | own window, optional network |
| Raspberry Pi / Debian / Ubuntu | without Docker as a systemd service | 8090 |

## Unraid

Search for "Datencollector" in **Community Applications** and click *Install*. Alternatively fetch the template manually (terminal):

```sh
mkdir -p /boot/config/plugins/dockerMan/templates-user
wget -O /boot/config/plugins/dockerMan/templates-user/my-Datencollector.xml \
  https://raw.githubusercontent.com/badfrog18/datacollector/main/unraid/datacollector.xml
```

Then **Docker → Add Container → template "Datencollector"**, check the port (default 8090), *Apply*. Data is stored in `/mnt/user/appdata/datacollector`.

* **Update:** Docker tab → *Check for updates* → *Apply update*. Then reload the web UI with Ctrl+F5.
* **USB devices** (RS485 adapter, IR head): in the template *Add another Path, Port, Variable, Label or Device* → *Device* → e.g. `/dev/serial/by-id/usb-…`.
* **Backups on another share:** change **Backup folder** under *Show more settings*, see [Configuration backup](backup.md).
  Startup only changes permissions and owner of this folder if it is empty or contains only collector backups.
* **KNX routing, KEBA (UDP 7090):** use network type *Host* (see [KNX](connections/knx.md), [Energy](connections/energy.md)).

## Docker / Docker Compose

```sh
docker run -d --name datacollector --restart unless-stopped \
  -p 8090:8080 -v /opt/datacollector-data:/data \
  -e TZ=Europe/Berlin ghcr.io/badfrog18/datacollector:latest
```

A compose example is in the repository (`docker-compose.yml`). Images are available for `amd64` and `arm64`.

### Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `TZ` | `Europe/Berlin` | Time zone (matters for day/month boundaries of meters) |
| `HTTPS` | `0` | `1` = HTTPS with a self-signed certificate, or `TLS_CERT`/`TLS_KEY` |
| `WEBUI_USER` / `WEBUI_PASSWORD` | – | Emergency admin, always works. When changed or removed, the old password stops working at the next start ([Users](users.md#emergency-access-and-forgotten-password)). Leave empty if not needed |
| `SESSION_HOURS` | `12` | Log out after this many idle hours |
| `BUFFER_MAX_MB` | `3072` | Buffer per database during outages |
| `INTERNAL_DB` | `1` | `0` = do not create the [internal database](databases.md#internal-database-sqlite) on a fresh install |
| `ALLOWED_HOSTS` | – | Accept only these host names, e.g. `collector.local,192.168.178.60` |
| `FORWARDED_ALLOW_IPS` | – | Reverse-proxy IPs whose `X-Forwarded-*` headers are trusted |
| `UPDATE_CHECK` | `1` | `0` disables the GitHub version check |
| `PUID` / `PGID` | `99` / `100` | User the container runs as |
| `BACKUP_DIR` | `<data folder>/backups` | Folder for the [configuration backup](backup.md), e.g. `/backups` with its own volume |
| `BACKUP_PASSPHRASE` | – | Passphrase for encrypted backups on the [additional backup destination](backup.md#additional-backup-destination-smb-s3-webdav), min. 12 characters; takes precedence over the interface |
| `MONITORING_TOKEN` | – | Token for `/health?details=1` and `/metrics` ([health check](monitoring.md)) |
| `HEALTHCHECK_STRICT` | `0` | `1` = Docker reports *unhealthy* when `/health` is `fail` |
| `LOG_LEVEL` | `INFO` | `DEBUG` for more detail |

## Windows

1. Download `Datencollector.exe` from the [latest release](https://github.com/badfrog18/datacollector/releases/latest) and start it. Windows SmartScreen warns the first time (unsigned): *More info → Run anyway*.
2. The UI opens in its own window (Edge WebView2). Closing the window keeps it running in the tray; quit via the tray icon.
3. Tray menu: *Open*, *Start with Windows*, *Install as Windows service …*, *Open data folder*, *Quit*.

* Data and log: `%LOCALAPPDATA%\Datencollector`, as a service `%ProgramData%\Datencollector`.
* **Windows service / server without login:** tray menu or `Datencollector.exe --service-install` (as administrator). With a domain account: `--service-user COMPANY\svc-collector` (password is prompted) or gMSA `--service-user COMPANY\gmsa-collector$`. Remove with `--service-remove`.
* If `%ProgramData%\Datencollector` belongs to another user and contains files before the first service installation, the installation aborts.
* If the service exits with an error during startup, Windows restarts it after 5 seconds; the reason is in `datacollector.log`. Services installed earlier get this only after running `--service-install` again.
* **Network access** (e.g. for viewers): *Users → Web access on the network*, choose a port, restart the program/service, add the firewall rule shown.
* More options: `--minimized`, `--no-window`, `--data <folder>`, `--port <no>`, `--set-password <user> <password>`.
* MSSQL with Windows authentication: see [Databases](databases.md#microsoft-sql-server).

## Raspberry Pi / Debian / Ubuntu

Requires a 64-bit system with Python ≥ 3.11 (Raspberry Pi OS Bookworm or newer, Pi 3/4/5).

```sh
curl -fsSL https://raw.githubusercontent.com/badfrog18/datacollector/main/linux/install.sh | sudo bash
```

* Installs to `/opt/datacollector`, data in `/var/lib/datacollector`, service `datacollector` under its own user.
* Settings: `/etc/default/datacollector`, then `sudo systemctl restart datacollector`.
* Update: run the same command again. Log: `journalctl -u datacollector -f`.
* Uninstall: `sudo bash /opt/datacollector/uninstall.sh`.

Continue with [Getting started](getting-started.md).
