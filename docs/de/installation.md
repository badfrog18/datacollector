# Installation

Der Datencollector läuft auf vier Arten. Die Oberfläche ist überall gleich.

| Plattform | Wann | Port |
|---|---|---|
| Unraid (Docker) | Heimserver mit Unraid | 8090 |
| Docker / Docker Compose | jeder Linux-Rechner, NAS, amd64 oder arm64 | 8090 |
| Windows 10/11, Windows Server | ohne Docker, eigenes Fenster oder Windows-Dienst | eigenes Fenster, optional Netzwerk |
| Raspberry Pi / Debian / Ubuntu | ohne Docker als systemd-Dienst | 8090 |

## Unraid

In **Community Applications** nach „Datencollector“ suchen und *Installieren*. Alternativ die Vorlage von Hand holen (Terminal):

```sh
mkdir -p /boot/config/plugins/dockerMan/templates-user
wget -O /boot/config/plugins/dockerMan/templates-user/my-Datencollector.xml \
  https://raw.githubusercontent.com/badfrog18/datacollector/main/unraid/datacollector.xml
```

Dann **Docker → Container hinzufügen → Vorlage „Datencollector“**, Port (Standard 8090) prüfen, *Anwenden*. Die Daten liegen in `/mnt/user/appdata/datacollector`.

* **Update:** Docker-Reiter → *Nach Updates suchen* → *Update anwenden*. Danach die Oberfläche mit Strg+F5 neu laden.
* **USB-Geräte** (RS485-Adapter, Lesekopf): in der Vorlage *Add another Path, Port, Variable, Label or Device* → *Device* → z. B. `/dev/serial/by-id/usb-…`.
* **Sicherungen auf eine andere Freigabe:** unter *Show more settings* den **Backup folder** ändern, siehe [Konfig-Sicherung](backup.md).
  Rechte und Besitzer dieses Ordners passt der Start nur an, wenn er leer ist oder nur Sicherungen des Collectors enthält.
* **KNX-Routing, KEBA (UDP 7090):** Netzwerktyp *Host* verwenden (siehe [KNX](connections/knx.md), [Energie](connections/energy.md)).

## Docker / Docker Compose

```sh
docker run -d --name datacollector --restart unless-stopped \
  -p 8090:8080 -v /opt/datacollector-data:/data \
  -e TZ=Europe/Berlin ghcr.io/badfrog18/datacollector:latest
```

Ein Beispiel für Compose liegt im Repository (`docker-compose.yml`). Das Image gibt es für `amd64` und `arm64`.

### Umgebungsvariablen

| Variable | Standard | Bedeutung |
|---|---|---|
| `TZ` | `Europe/Berlin` | Zeitzone (wichtig für Tages-/Monatsgrenzen bei Zählern) |
| `HTTPS` | `0` | `1` = HTTPS mit selbstsigniertem Zertifikat, oder `TLS_CERT`/`TLS_KEY` |
| `WEBUI_USER` / `WEBUI_PASSWORD` | – | Notfall-Admin, funktioniert immer. Geändert oder entfernt gilt das alte Passwort ab dem nächsten Start nicht mehr ([Benutzer](users.md#notfall-zugang-und-passwort-vergessen)). Leer lassen, wenn nicht gebraucht |
| `SESSION_HOURS` | `12` | Abmeldung nach so vielen Stunden ohne Nutzung |
| `BUFFER_MAX_MB` | `3072` | Puffer je Datenbank bei Ausfall |
| `INTERNAL_DB` | `1` | `0` = bei Neuinstallation keine [interne Datenbank](databases.md#interne-datenbank-sqlite) anlegen |
| `ALLOWED_HOSTS` | – | nur diese Hostnamen annehmen, z. B. `collector.local,192.168.178.60` |
| `FORWARDED_ALLOW_IPS` | – | IPs von Reverse-Proxies, deren `X-Forwarded-*` gelten |
| `UPDATE_CHECK` | `1` | `0` schaltet die Versionsabfrage bei GitHub ab |
| `PUID` / `PGID` | `99` / `100` | Benutzer, unter dem der Container läuft |
| `BACKUP_DIR` | `<Datenordner>/backups` | Ordner für die [Konfig-Sicherung](backup.md), z. B. `/backups` mit eigenem Volume |
| `BACKUP_PASSPHRASE` | – | Passphrase für verschlüsselte Sicherungen am [zusätzlichen Sicherungsziel](backup.md#zusatzliches-sicherungsziel-smb-s3-webdav), mind. 12 Zeichen; hat Vorrang vor der Oberfläche |
| `MONITORING_TOKEN` | – | Token für `/health?details=1` und `/metrics` ([Health-Check](monitoring.md)) |
| `HEALTHCHECK_STRICT` | `0` | `1` = Docker meldet *unhealthy*, wenn `/health` `fail` ist |
| `LOG_LEVEL` | `INFO` | `DEBUG` für mehr Details |

## Windows

1. `Datencollector.exe` aus dem [neuesten Release](https://github.com/badfrog18/datacollector/releases/latest) laden und starten. Windows SmartScreen warnt beim ersten Mal (nicht signiert): *Weitere Informationen → Trotzdem ausführen*.
2. Die Oberfläche öffnet sich in einem eigenen Fenster (Edge WebView2). Fenster schließen = weiter im Infobereich, Beenden über das Tray-Symbol.
3. Tray-Menü: *Öffnen*, *Mit Windows starten*, *Als Windows-Dienst einrichten …*, *Datenordner öffnen*, *Beenden*.

* Daten und Log: `%LOCALAPPDATA%\Datencollector`, als Dienst `%ProgramData%\Datencollector`.
* **Windows-Dienst / Server ohne Anmeldung:** Tray-Menü oder `Datencollector.exe --service-install` (als Administrator). Mit Domänenkonto: `--service-user FIRMA\svc-collector` (Passwort wird abgefragt) oder gMSA `--service-user FIRMA\gmsa-collector$`. Entfernen mit `--service-remove`.
* Gehört `%ProgramData%\Datencollector` vor der ersten Dienst-Installation einem anderen Benutzer und enthält Dateien, bricht die Installation ab.
* Beendet sich der Dienst beim Start mit einem Fehler, startet Windows ihn nach 5 Sekunden neu; der Grund steht in `datacollector.log`. Bereits installierte Dienste bekommen das erst nach erneutem `--service-install`.
* **Zugriff aus dem Netzwerk** (z. B. für Betrachter): Reiter *Benutzer → Web-Zugang im Netzwerk* einschalten, Port wählen, Programm/Dienst neu starten, Firewall-Regel laut Hinweis anlegen.
* Weitere Parameter: `--minimized`, `--no-window`, `--data <Ordner>`, `--port <Nr>`, `--set-password <benutzer> <passwort>`.
* MSSQL mit Windows-Anmeldung: siehe [Datenbanken](databases.md#microsoft-sql-server).

## Raspberry Pi / Debian / Ubuntu

Voraussetzung: 64-Bit-System mit Python ≥ 3.11 (Raspberry Pi OS Bookworm oder neuer, Pi 3/4/5).

```sh
curl -fsSL https://raw.githubusercontent.com/badfrog18/datacollector/main/linux/install.sh | sudo bash
```

* Installiert nach `/opt/datacollector`, Daten in `/var/lib/datacollector`, Dienst `datacollector` unter eigenem Benutzer.
* Einstellungen: `/etc/default/datacollector`, danach `sudo systemctl restart datacollector`.
* Update: denselben Befehl erneut ausführen. Log: `journalctl -u datacollector -f`.
* Deinstallation: `sudo bash /opt/datacollector/uninstall.sh`.

Weiter mit den [ersten Schritten](getting-started.md).
