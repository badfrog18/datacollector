# Datencollector

🇬🇧 [English](README.md) · 🇩🇪 **Deutsch**

Liest Werte aus Geräten und schreibt sie in eine oder mehrere Datenbanken. Läuft als Docker-Container (z. B. auf Unraid), als Windows-Programm oder direkt auf einem Raspberry Pi.

* **Quellen (Verbindungen):** Siemens S7 (S7CommPlus), Siemens S7 (PUT/GET), Modbus TCP mit Gerätevorlagen (Wechselrichter SMA, Fronius, SolarEdge/SunSpec, Huawei, Kostal, Victron, Sungrow, SolaX, GoodWe, Growatt; Zähler Eastron und Siemens SENTRON PAC; Wallboxen KEBA, Alfen, Phoenix/Wallbe, Webasto, Mennekes; Wärmepumpen Lambda, iDM, Stiebel Eltron, Nibe), Modbus RTU (RS485), MQTT, OPC UA, BACnet/IP, EtherNet/IP (Allen-Bradley, Omron), SNMP, Fronius (Solar API), KEBA-Wallbox (UDP), go-e Charger, evcc, HTTP/REST (JSON), Shelly, Tasmota, Home Assistant, IP-Symcon, Creality-3D-Drucker (K1/K2), KNX (KNXnet/IP), Stromzähler-Lesekopf (SML/D0, USB/TCP/WLAN), Wasserzähler (AI-on-the-Edge), SQL-Abfragen (MSSQL/MariaDB/PostgreSQL), berechnete Variablen (Formeln, auch mit `integral`/`delta`/`mean`), Simulator
* **Geräteliste:** alle unterstützten Geräte mit Schnittstelle und Teststand stehen in [GERAETE.md](GERAETE.md).
* **Ziele (Datenbanken):** **interne Datenbank (SQLite, ohne Server, bei Neuinstallation schon angelegt)**, InfluxDB 2.x, InfluxDB 3.x (Core/Enterprise), Microsoft SQL Server, MariaDB/MySQL, PostgreSQL, TimescaleDB – pro Verbindung auswählbar; beim Wechsel lassen sich die [alten Werte übernehmen](https://badfrog18.github.io/datacollector/databases/#alte-werte-ubernehmen)
* **Verlauf und Benutzer:** Diagramme direkt aus der Datenbank, voreingestellte Ansichten für Betrachter im Browser, Benutzerverwaltung mit Rollen (Admin/Bearbeiter/Betrachter) und Anmeldung mit Active-Directory-Konto
* **Ausfälle erkennen:** optionaler **Verbindungsstatus** 1/0 je Verbindung als eigene Variable, Lücken im Verlauf nach dem Takt der Variable, hängende Geräte und Datenbanken werden nach Sekunden gemeldet, automatisches Neuverbinden
* **Überwachung:** Verbindungstest in Stufen (DNS → Ping → Port → Protokoll → Testwert) mit Fehlererklärung, Diagnose-Seite (Lesedauern, Schreibraten, Puffer, Auslastung der Datenbanken), dauerhaftes **Log der Fehler und Warnungen** mit XML/TXT-Export, Meldung „Datenbank fast voll“, Benachrichtigung bei Störungen, Grenzwert-Alarme und Anomalie-Erkennung (gelerntes Tagesprofil) je Variable
* **Dashboard und App:** Kacheln mit Live-Werten, Gauges, Verlaufslinien, Energiefluss, Verbrauchsbalken, Zustands-Zeitleiste, Heatmap und Anlagenbild unter `/dashboard`, als App aufs Handy installierbar (PWA)
* **Android-App** (ohne Google-Dienste, APK am GitHub-Release): Dashboard, Ansichten, Kopplung per QR-Code, Homescreen-Widget und Alarm-Benachrichtigungen (ntfy für Sofort-Push). [Wiki](https://badfrog18.github.io/datacollector/android/)
* **Berichte:** Verbrauchsberichte als PDF/CSV je Tag, Woche, Monat oder Jahr, zeitgesteuert per Mail, Telegram & Co.
* **Einheit je Variable** (W, kWh, °C …) in Oberfläche, Alarmen, Berichten, SQL-Spalte bzw. InfluxDB-Tag und Grafana; **Aufbewahrung und Verdichtung** je Datenbank (opt-in)
* **Schnittstellen:** REST-API `/api/v1` mit API-Tokens und OpenAPI-Doku (`/api-docs`), **MCP-Server** `/mcp` für KI-Assistenten wie Claude, `/health` und Prometheus-`/metrics`
* **Konfig-Sicherung:** täglich automatisch, Herunterladen, Hochladen, Wiederherstellen, zusätzlich verschlüsselt auf SMB, S3 oder WebDAV; eigene Gerätevorlagen exportieren/importieren; fertige **Grafana-Dashboards** für alle Datenbanken unter [grafana/](grafana/README.md)
* **Sprachen:** Deutsch, English, Français, Italiano, Español, Nederlands, Polski, Čeština – pro Benutzer umschaltbar (siehe *Sprache*)

Alles wird über die Weboberfläche eingerichtet: Verbindung anlegen, Variablen wählen, starten.

📖 **Wiki / Dokumentation:** [badfrog18.github.io/datacollector](https://badfrog18.github.io/datacollector/) (Deutsch und Englisch, auch unter [docs/de](docs/de/index.md)) – Installation, jeder Verbindungstyp mit Einstellungen und Fehlerbehebung, Datenbanken, Zähler, Benutzer, FAQ.

▶️ **Video:** [Vorstellung des Datencollectors auf YouTube](https://www.youtube.com/watch?v=XSsuayWTrSs)

![Verlauf](docs/img/history.png)

## Inhalt

| Pfad | Zweck |
|---|---|
| `app/main.py` | Startpunkt: baut WebUI-Server und REST-API (FastAPI) zusammen, Versionsnummer |
| `app/web/` | Endpunkte der WebUI und REST-API, je Thema eine Datei; Zugriffsrechte in `guard.py` |
| `app/collector.py` | Ein Lese-Thread pro Verbindung, automatische Wiederverbindung |
| `app/targets.py` | Schreibziele (InfluxDB 2, MSSQL, MariaDB, PostgreSQL, SQLite), je Ziel eigener Schreib-Thread und Puffer |
| `app/influx3.py`, `app/timescale.py` | Schreibziele InfluxDB 3 und TimescaleDB |
| `app/migrate.py`, `app/migrate_io.py` | Alte Werte von einer Datenbank in eine andere übernehmen |
| `app/diskqueue.py` | Festplatten-Puffer bei Datenbank-Ausfall (`/data/puffer/`) |
| `app/notify.py` | Benachrichtigungen bei Störungen |
| `app/alarms.py` | Grenzwert-Alarme je Variable (Auswertung) |
| `app/formula.py` | Formel-Parser für berechnete Variablen (ohne `eval`) |
| `app/diag.py` | Verbindungstest in Stufen, Diagnose-Daten, Maskierung von Geheimnissen |
| `app/eventlog.py`, `app/logexport.py` | Dauerhaftes Log der Fehler und Warnungen, Export als XML/TXT |
| `app/backup.py` | Automatische Konfig-Sicherung und Wiederherstellen |
| `app/remote_backup.py` | Zusätzliches Sicherungsziel (SMB, S3, WebDAV), AES-Verschlüsselung |
| `app/api_v1.py`, `app/apitokens.py` | REST-API `/api/v1` und API-Tokens |
| `app/mcp_server.py` | MCP-Server `/mcp` für KI-Assistenten |
| `app/health.py` | `/health` und Prometheus-`/metrics` |
| `app/dashboard.py` | Dashboards (Kacheln) |
| `app/report.py` | Verbrauchsberichte (PDF/CSV) und Versand |
| `app/retention.py` | Aufbewahrung und Verdichtung je Datenbank |
| `app/devtemplates.py` | Eigene Gerätevorlagen (Export/Import) |
| `app/units.py` | Einheit je Variable |
| `app/auth.py` | Benutzer, Rollen, Anmeldung (lokal und Active Directory/LDAP), Ansichten, Änderungsprotokoll |
| `app/i18n.py` | Übersetzung für Benachrichtigungen und das Windows-Tray |
| `app/static/i18n.js` | Sprachumschaltung der Weboberfläche |
| `app/static/lang/` | Sprachdateien (`en.json`, `fr.json` …), eine Datei pro Sprache |
| `tools/i18n_check.py` | Prüft die Sprachdateien (fehlende Texte, Platzhalter) |
| `app/updates.py` | Update-Suche (alle Versionen) und Update mit einem Klick (Windows) |
| `app/store.py` | Konfiguration in SQLite unter `/data/collector.db` |
| `app/plugins/` | Verbindungstypen. Jede Datei = ein Typ, wird automatisch geladen |
| `app/static/` | Weboberfläche |
| `unraid/datacollector.xml` | Unraid-Vorlage (auch für Community Applications) |
| `unraid/icon.png`, `unraid/icon.svg` | Programm-Icon |
| `unraid/CA-EINREICHUNG.md` | Anleitung und Forum-Text für die Aufnahme in Community Applications |
| `docs/de/`, `docs/en/`, `mkdocs.yml` | Wiki (MkDocs), wird bei jedem Push als GitHub Pages veröffentlicht |
| `tools/gen_docs.py` | Erzeugt die Einstellungs-Tabellen im Wiki aus den Plugins |
| `grafana/`, `tools/gen_grafana.py` | Grafana-Dashboards (DE/EN) und ihr Generator |
| `tests/` | Tests (`pytest`) |
| `docs/img/` | Bildschirmfotos für GitHub-Seite und Wiki (Demo-Daten) |
| `ca_profile.xml` | Repo-Profil für Unraid Community Applications |
| `docker-compose.yml` | Beispiel für Docker Compose |
| `build-on-unraid.sh` | Baut das Image direkt auf Unraid und installiert die Vorlage |
| `linux/install.sh` | Installation ohne Docker (Raspberry Pi, Debian, Ubuntu) |
| `windows/` | Windows-Programm (Start, Dienst, Build-Skript) |

## Installation auf Unraid

Bei jedem Push auf `main` baut GitHub Actions das Image `ghcr.io/badfrog18/datacollector:latest`.

Der Datencollector ist in **Community Applications** enthalten: dort nach „Datencollector“ suchen und *Installieren*; dann entfällt Schritt 1.

1. Vorlage auf den Unraid-Server holen (Terminal):
   ```
   mkdir -p /boot/config/plugins/dockerMan/templates-user
   wget -O /boot/config/plugins/dockerMan/templates-user/my-Datencollector.xml \
     https://raw.githubusercontent.com/badfrog18/datacollector/main/unraid/datacollector.xml
   ```
2. Unraid: **Docker → Container hinzufügen → Vorlage „Datencollector“**. Port (Standard 8090) setzen, anwenden. Das Feld *Emergency admin password* (erweiterte Ansicht) ist nur ein Notfall-Zugang und bleibt am besten leer. Die Vorlage ist für Community Applications englisch beschriftet; die Sprache der Weboberfläche ist oben rechts umschaltbar. Unter *Backup folder* (erweiterte Ansicht) können die Konfig-Sicherungen auf eine andere Freigabe gelegt werden.
3. WebUI öffnen: `http://<unraid-ip>:8090`. Beim ersten Start fragt sie nach dem **Einrichtungscode**: Er steht im Container-Log (Docker → Datencollector → *Logs*, Zeile „ERSTEINRICHTUNG“) und in `/mnt/user/appdata/datacollector/EINRICHTUNGSCODE.txt`. Code eingeben und den ersten Admin anlegen.

**Update:** In Unraid im Docker-Reiter „Nach Updates suchen“ und beim Container „Update anwenden“ klicken (oder „Aktualisierung erzwingen“). Danach die Weboberfläche mit Strg+F5 neu laden. Die Konfiguration bleibt in `/mnt/user/appdata/datacollector`. Die laufende Version steht unter `http://<unraid-ip>:8090/api/status`.

Ohne GitHub geht es weiterhin lokal: Ordner nach `/mnt/user/appdata/datacollector-src` kopieren und `bash build-on-unraid.sh` ausführen.

## Einrichtung in der WebUI

1. Reiter **Datenbanken → + Neue Datenbank**: Typ wählen (Interne Datenbank, InfluxDB 2.x, InfluxDB 3.x, MSSQL, MariaDB, PostgreSQL, TimescaleDB), Zugangsdaten eintragen → *Verbindung testen* → *Speichern*. Es können beliebig viele Datenbanken angelegt werden. Bei einer Neuinstallation gibt es schon eine **Interne Datenbank** (SQLite, Datei im Datenordner, 1 GB, Aufbewahrung ab Werk an; abschaltbar mit `INTERNAL_DB=0`), dann kann dieser Schritt entfallen.
   InfluxDB-Token unter *Load Data → API Tokens* anlegen (Schreibrecht auf den Bucket genügt).
2. **+ Neue Verbindung** → Typ wählen (z. B. *Siemens S7 (S7CommPlus)*, *Fronius (Solar API)*, *Modbus TCP*), IP bzw. Zugangsdaten eintragen. Die Hinweise zu den einzelnen Typen stehen weiter unten.
3. **Variablen suchen** liest die verfügbaren Werte aus dem Gerät (bei der SPS die Symboltabelle, bei Modbus die gewählte Gerätevorlage) – anhaken und übernehmen. Oder **+ Variable** und Adresse eintippen.
4. In den Einstellungen der Verbindung unter **Schreiben nach** die Datenbanken anhaken. Nichts angehakt = in alle aktiven Datenbanken.
5. **Verbindung testen** prüft Adresse, Erreichbarkeit, Port und Protokoll in Stufen und liest alles einmal, ohne zu schreiben. Dann **Starten**.

Weitere Funktionen mit eigener Wiki-Seite: [Verbindungstest und Diagnose](https://badfrog18.github.io/datacollector/diagnostics/), [Berechnet (Formel)](https://badfrog18.github.io/datacollector/connections/formula/), [Konfig-Sicherung](https://badfrog18.github.io/datacollector/backup/), [Grafana-Dashboards](https://badfrog18.github.io/datacollector/grafana/).

### Adressen (Siemens S7)

* Symbolisch (nur S7CommPlus, auch optimierte DBs): `Datenbaustein.Variable`, z. B. `PV_Daten.Leistung`, `Motor.Status.Ein`. Structs/Arrays werden in einzelne Felder zerlegt.
* Absolut (beide S7-Typen): `DB1.DBD0` (REAL), `DB1.DBW4` (INT), `DB1.DBX6.0` (BOOL), `DB1.DBB7`, `MW10`, `M0.1`, `E0.0`/`I0.0`, `A0.0`/`Q0.0`.
  Datentyp `auto` errät aus der Adresse (DBD → REAL, DBW → INT). Für DINT/DWORD/UINT etc. Typ explizit wählen.
  Absolute Adressen in DBs funktionieren nur bei **nicht optimierten** Bausteinen.
* S7CommPlus: Mit *Programmänderung prüfen alle (s)* (Standard 30, 0 = aus) erkennt der Collector einen Download in die SPS und lädt die Symboltabelle neu. Zusätzlich lädt er sie bei Lesefehlern, alle *Symboltabelle zyklisch neu laden (s)* (Standard 900, 0 = aus) und per Button **Symbole neu laden** neu; das fängt auch geänderte FBs in Multiinstanzen ab. Umlaute in Bausteinnamen werden richtig angezeigt (alte gespeicherte Adressen korrigiert der Collector beim Start). Rohbytes werden als Fehler gemeldet statt geschrieben, bei unbekannter Adresse nennt die Meldung die passende Groß-/Kleinschreibung. Beim Speichern einer Variable wird die Adresse gegen die SPS geprüft (Rückfrage „Trotzdem speichern?“).

### So landen die Daten in der Datenbank

**InfluxDB:** Measurement = Verbindungsname (oder eigenes, pro Verbindung oder Variable), Tag `connection=<Verbindungsname>` + eigene Tags (z. B. `standort=keller`), Feld = Variablenname, Wert × Faktor + Offset. Alle Zahlen werden als Float geschrieben, damit es keine Feldtyp-Konflikte gibt (InfluxDB lehnt z. B. `21` nach `21.4` im selben Feld ab).

**InfluxDB 3.x:** Tabelle = Measurement, je Variable eine Spalte, Datenbank und API-Token statt Organisation und Bucket. Keine Verdichtung alter Werte, Core ist auf 5 Datenbanken und 500 Spalten je Tabelle begrenzt. Details im [Wiki](https://badfrog18.github.io/datacollector/databases/).

**TimescaleDB:** wie PostgreSQL, zusätzlich Aufteilung nach Zeit und automatische Komprimierung (gemessen 10–15 statt 184 Byte je Wert). Details und Umbau vorhandener Tabellen im [Wiki](https://badfrog18.github.io/datacollector/databases/).

**MSSQL / MariaDB / PostgreSQL:** In der Datenbank-Einstellung werden zwei Dinge gewählt:

* **Tabellen:** *Eine Tabelle für alle Werte* (Name im Feld *Tabelle*, Standard `messwerte`) oder *Eigene Tabelle je Measurement*. Dann bestimmt das Feld **Measurement / Tabelle** der Verbindung oder einzelner Variablen, in welche Tabelle geschrieben wird, z. B. Verbindung „Fronius“ mit Measurement `pv` → Tabelle `pv`, Variable „Ladestrom“ mit Measurement `wallbox` → Tabelle `wallbox`. Optional mit Präfix (`dc_` → `dc_pv`). Namen werden für SQL vereinfacht: klein, Umlaute ausgeschrieben, Leer- und Sonderzeichen werden `_` („PV Anlage“ → `pv_anlage`).
* **Format:** *Zeilen* (eine Zeile pro Wert, siehe unten) oder *Spalten* (eine Zeile pro Zeitpunkt, jede Variable eine eigene Spalte). Das Spaltenformat ist in Excel/Grafana oft übersichtlicher.

**Fehlende Tabellen werden automatisch angelegt**, im Spaltenformat auch fehlende Spalten (`ALTER TABLE … ADD`), sobald eine neue Variable dazukommt. Bestehende Tabellen und Daten werden nie verändert oder gelöscht. Alte Einstellungen schreiben unverändert weiter in eine Tabelle im Zeilenformat.

Zeilenformat:

| Spalte | Inhalt |
|---|---|
| `id` | laufende Nummer |
| `zeit` | Zeitstempel in **UTC** (Millisekunden) |
| `measurement` | wie bei InfluxDB |
| `verbindung` | Name der Verbindung |
| `feld` | Variablenname (bei Structs/JSON z. B. `Motor.Status`) |
| `wert_num` | Zahlenwert (bool als 0/1) |
| `wert_text` | Textwert, falls keine Zahl |
| `tags` | weitere Tags als JSON |

Spaltenformat: `id`, `zeit` (UTC), `verbindung`, `tags` und je Variable eine Spalte (Name vereinfacht wie oben; heißt eine Variable `zeit`, `id`, `verbindung`, `measurement` oder `tags`, bekommt die Spalte ein `v_` davor). Der Spaltentyp richtet sich nach dem ersten Wert: Zahl (bool als 0/1) oder Text. Kommt später ein Text in eine Zahlenspalte, wird er wenn möglich umgewandelt, sonst übersprungen und im Log gemeldet.

Beispiel (PostgreSQL), letzter Wert je Feld im Zeilenformat:
```sql
SELECT DISTINCT ON (verbindung, feld) verbindung, feld, zeit, wert_num
FROM messwerte ORDER BY verbindung, feld, zeit DESC;
```
Beispiel Spaltenformat, Tabelle `pv`: `SELECT zeit, leistung, energie_heute FROM pv ORDER BY zeit DESC LIMIT 10;`

Der Datenbank-Benutzer braucht Rechte für `CREATE TABLE` und (Spaltenformat) `ALTER TABLE` sowie `INSERT` und `SELECT` (für den Verlauf). Wer keine Schemarechte vergeben will, legt die Tabellen vorher selbst an.

### Alte Werte in eine andere Datenbank übernehmen

Beim Wechsel der Datenbank kopiert der Collector die bisherigen Werte: **Datenbanken** → Ziel wählen → **Alte Werte übernehmen** → Quelle → **Vorschau** → **Übernahme starten**. Es geht von jedem Datenbanktyp in jeden. Die Quelle wird nur gelesen, schon vorhandene Werte werden ausgelassen, nach Abbruch oder Neustart geht es weiter (nur Admin). Grenzen im [Wiki](https://badfrog18.github.io/datacollector/databases/#alte-werte-ubernehmen).

### Status einer Verbindung

* **verbunden**: alle Variablen liefern Werte.
* **Warnung**: die Verbindung steht, aber einzelne Variablen liefern keinen Wert (z. B. falsche OID, Register oder Gruppenadresse). Unter dem Namen der Verbindung steht, welche Variablen betroffen sind und warum; in der Tabelle sind sie rot markiert. Die übrigen Werte werden normal geschrieben.
* **Fehler**: das Gerät ist nicht erreichbar; der Collector versucht es automatisch weiter (Grund steht ebenfalls unter dem Namen).

### Puffer bei Datenbank-Ausfall

Fällt eine Datenbank aus, puffert der Collector für genau diese Datenbank und schreibt alles nach, sobald sie wieder erreichbar ist; die anderen laufen unabhängig weiter.
* Nach 30 s Ausfall (oder ab 20 000 wartenden Datensätzen) wandert der Puffer auf die Festplatte (`/data/puffer/`, unter Windows im Datenordner). Er übersteht damit auch einen Neustart des Containers bzw. Rechners.
* Größe pro Datenbank im Reiter **Datenbanken → Puffer bei Ausfall**, Standard **3 GB**. Ein Wert braucht ca. 130 Byte, 1 GB ≈ 8 Mio. Werte. Beispiel: 100 Variablen im Sekundentakt = 4,3 Mio. Werte in 12 h ≈ 560 MB.
* Ist der Puffer voll, werden die ältesten Werte verworfen. Ab dem eingestellten Füllstand (Standard 80 %) kommt eine Warnung über die Benachrichtigung.

### Schreiben nur bei Änderung

Standardmäßig wird jeder gelesene Wert geschrieben (jede Abfrage). In den Verbindungseinstellungen kann **Schreiben: nur bei Änderung** gewählt werden:
* **Totzone:** geschrieben wird erst, wenn sich der Wert um *mehr* als diesen Betrag gegenüber dem zuletzt geschriebenen Wert ändert (z. B. `0.5` für 0,5 °C). `0` = jede Änderung.
* **Spätestens schreiben nach (s):** Pflicht-Schreiben, auch wenn sich nichts ändert (Standard 600 s), damit Diagramme keine Lücken haben. `0` = nie.
* Jede Variable kann das überschreiben (z. B. Zählerstände immer schreiben, Temperaturen nur bei Änderung). Die Anzeige in der Oberfläche zeigt weiterhin jeden gelesenen Wert.

### Abfrageintervall je Variable

Feld **Abfrageintervall (s)** im Variablen-Dialog, leer = wie Verbindung (z. B. Leistung jede Sekunde, Zählerstand nur stündlich). Bereich 0,1 s bis 7 Tage; für mehrere Variablen über *Gemeinsam bearbeiten …* (`0` = zurück auf das Verbindungsintervall). Nach Verzögerungen wird nicht nachgeholt; nach einem Verbindungsausfall werden die Variablen sofort neu gelesen. Auch in CSV (`intervall_s`), Konfigurations-Export, Gerätevorlagen (`interval_s`) und REST (`interval_s`).

### Aufzeichnen nur wenn

Feld **Aufzeichnen nur wenn** an Verbindung und Variable, mit der Formel-Syntax, z. B. `status == "printing"` oder `[Fronius/PAC] > 50`. Ist die Bedingung nicht erfüllt oder fehlt ein Wert, wird nicht in die Datenbank geschrieben; Live-Werte, Alarme, Zähler und Anomalie-Erkennung laufen weiter. Die Bedingung der Variable ersetzt die der Verbindung (`1` = immer), leer = immer aufzeichnen. CSV-Spalte `bedingung`, Gerätevorlagen `write.condition`.

### Massenänderungen und CSV

* **Mehrere Verbindungen:** in der Verbindungsliste *Mehrere auswählen* anklicken, Verbindungen anhaken und dann **Starten**, **Stoppen**, **Löschen** oder **Bearbeiten …**: Abfrageintervall, Measurement, Tags hinzufügen, Schreibmodus/Totzone/Spätestens-schreiben und Ziel-Datenbanken für alle gewählten Verbindungen. Nur ausgefüllte bzw. angehakte Felder werden geändert.

* In der Variablenliste links Variablen anhaken (oben alle auf einmal). Dann **Aktivieren**, **Deaktivieren**, **Löschen** oder **Gemeinsam bearbeiten …**: Faktor, Offset, Measurement, Tags hinzufügen, Schreibmodus/Totzone, Abfrageintervall, Aufzeichnen-Bedingung sowie z. B. Datentyp oder Byte-Reihenfolge für alle gewählten Variablen. Nur ausgefüllte Felder werden geändert.
* **CSV exportieren** lädt die Variablenliste als CSV (Trennzeichen `;`, öffnet direkt in Excel). Bearbeiten, speichern und mit **CSV importieren** wieder einlesen: Zeilen mit vorhandenem Namen werden aktualisiert, neue Namen angelegt. Spalten: `name`, `enabled` (1/0), `scale`, `offset`, `measurement`, `tags` (`a=b,c=d`), `schreiben` (`immer`/`aenderung`, leer = wie Verbindung), `totzone`, `spaetestens_s`, `einheit`, `intervall_s`, `bedingung` und dahinter die Parameter des Verbindungstyps (z. B. `address`, `datatype`). So lassen sich auch Variablen von einer Verbindung auf eine andere kopieren.

## Verlauf (Datenbank-Viewer)

Reiter **Verlauf**: Datenbank wählen, links bis zu 8 Variablen anhaken, Zeitraum wählen (1 h … 5 Jahre). Die Werte werden direkt aus der gewählten Datenbank gelesen und auf ca. 1 Punkt pro Bildschirmpixel gemittelt, damit auch ein Jahr flott lädt. Im Diagramm Bereich aufziehen = Zoom, Doppelklick = zurück; beim Überfahren der Kurve zeigt ein Feld neben dem Mauszeiger Zeit und Wert (zusätzlich in der Legende); *CSV* exportiert die angezeigten Daten. Zeiten ohne Wert (z. B. bei *Schreiben nur bei Änderung*) werden überbrückt, die Linie läuft durch und das Feld am Mauszeiger zeigt den zuletzt gültigen Wert. Wer Ausfälle sehen will, wählt *Lücke ab 15 min / 1 h / 6 h zeigen*: dann wird die Linie bei längeren Pausen unterbrochen (einzelne Werte dazwischen erscheinen als Punkt). Die Einstellung gilt auch auf der Betrachter-Seite und wird im Browser gemerkt. Standardmäßig bekommt jede Variable ein eigenes Diagramm (unterschiedliche Einheiten), abschaltbar.

Die Variablenliste links zeigt lange Namen vollständig, fasst Variablen mit gemeinsamem Präfix (z. B. DB-Name) unter einer Zwischenüberschrift zusammen und lässt Verbindungen und Gruppen auf- und zuklappen; die Seitenleiste ist an der unteren rechten Ecke breiter ziehbar. Y-Achse, Legende und Tooltip zeigen die **Einheit** der Variable (Feld *Einheit* im Variablen-Dialog, bei *Variablen suchen* oft vorbelegt).

### Zähler: Verbrauch je Stunde, Tag, Woche, Monat, Jahr

Für Strom-, Wasser-, Gas- und Wärmezähler (Lesekopf, AI-on-the-Edge, Modbus-Zähler, Smart Meter, Wallbox-Energiezähler …):

1. Variable **Bearbeiten → Zähler**: *Zählerart* (Strom – Bezug, Strom – Einspeisung, Wasser, Gas, Wärme, sonstiger) und *Einheit* (kWh, m³, l …) wählen. Beim **Variablen suchen** sind Zählerstände von Leseköpfen (OBIS 1.8.x = Bezug, 2.8.x = Einspeisung, Tasmota `Total_in`/`Total_out`) und AI-on-the-Edge (Wasser, m³) schon vorbelegt.
2. Im Reiter **Verlauf** oben **Verbrauch je Stunde / Tag / Woche / Monat / Jahr** wählen: Balken mit dem Verbrauch je Zeitraum (Ortszeit). Bezug und Einspeisung zusammen angehakt (*Jede Variable eigenes Diagramm* aus) erscheinen als Balkenpaar. Beim Überfahren zeigt ein Feld Verbrauch und Zählerstand am Beginn und Ende; unter dem Diagramm steht eine **Tabelle** mit Summe und allen Zählerständen (z. B. Ablesung am Monatsersten). *CSV* exportiert die Tabelle.
3. **Stichtag** (MM-TT): Beginn des Jahresverbrauchs, z. B. `10-01`, wenn der Netzbetreiber am 1. Oktober abliest.
4. Als Ansicht gespeichert (*Darstellung: Verbrauch je …*) sehen auch Betrachter die Balken.

Der Verbrauch ist die Differenz der Zählerstände; das funktioniert auch mit Variablen, die nicht als Zähler gekennzeichnet sind, und mit Daten, die schon in der Datenbank liegen. Als Zähler gekennzeichnet bereinigt der Collector den Stand vor dem Schreiben:
* **0-Werte** (typischer Lesefehler) werden verworfen, kleines Rückwärtslaufen durch Rundung ignoriert.
* **Überlauf bei** (z. B. `65536` für 16-Bit-, `4294967296` für 32-Bit-Register, `100000` für ein 5-stelliges Zählwerk): Springt der Zähler über diese Grenze auf 0, läuft der gespeicherte Stand einfach weiter.
* **Zählertausch:** Springt der Stand deutlich zurück (oder mit *Max. Verbrauch pro Stunde* unplausibel nach oben), wird er erst übernommen, wenn 3 Werte hintereinander dazu passen. Dann läuft der gespeicherte Stand nahtlos weiter, die Verbrauchsbalken bleiben richtig. Einzelne Ausreißer werden verworfen.
* In der Variablenliste steht dann zusätzlich der Rohwert („Zähler zeigt …“) und das letzte Ereignis (Überlauf, Zählertausch erkannt, Wert verworfen). *Bereinigung neu beginnen* im Variablen-Dialog setzt das zurück.
* Ohne Überlauf/Tausch ist der gespeicherte Stand identisch mit dem Zähler. Der Zustand der Bereinigung bleibt über Neustarts erhalten.

### Voreingestellte Ansichten (für Betrachter)

Im Reiter **Verlauf** Datenbank und Variablen wählen und **Als Ansicht speichern …**: Name, Standard-Zeitraum, ein oder mehrere Diagramme. Freigabe *für alle Betrachter* oder nur für ausgewählte Betrachter. Über *– Ansicht laden –* lässt sich eine Ansicht wieder öffnen, ändern (gleicher Name überschreibt) oder löschen.

Betrachter melden sich im Browser an und landen auf **`/ansicht`**: links die freigegebenen Ansichten, rechts die Diagramme. Sie können nur den **Zeitraum** ändern (1 h … 1 Jahr, *Von/bis*, mit der Maus zoomen, Doppelklick = zurück), Auto-Aktualisierung einschalten und die Werte als CSV laden. Variablen, Verbindungen und Einstellungen sehen sie nicht; der Server liefert ihnen nur die Daten der freigegebenen Ansichten. Direktlink auf eine Ansicht: `http://<server>:8090/ansicht#<Nr>`.

## Benutzer und Anmeldung

Gilt für alle Versionen (Docker/Unraid, Raspberry Pi, Windows). Die Oberfläche ist **nie ohne Anmeldung** erreichbar. Beim ersten Start legt man auf der Seite **Ersteinrichtung** mit dem **Einrichtungscode** den ersten Admin an. Der Code steht im Protokoll (Docker-Log, `journalctl -u datacollector`) und in `EINRICHTUNGSCODE.txt` im Datenordner; er gilt nur bis zur Einrichtung. Das Windows-Fenster ist automatisch angemeldet, dort den ersten Admin im Reiter **Benutzer** anlegen. Bestehende Installationen mit `WEBUI_PASSWORD` melden sich einfach mit diesem Benutzer/Passwort an.

| Rolle | darf |
|---|---|
| **Admin** | alles: Verbindungen, Variablen, Datenbanken, Benachrichtigung, Sicherung, Benutzer, Domänen-Anmeldung |
| **Bearbeiter** | Verbindungen, Variablen, Verlauf und Ansichten (keine Datenbanken, Benachrichtigung, Sicherung, Benutzer und keine SQL-Abfragen als Quelle) |
| **Betrachter** | nur die freigegebenen Ansichten unter `/ansicht`, Zeitraum frei wählbar |

* Benutzer anlegen, sperren, Passwort zurücksetzen, Rolle ändern; jeder kann sein eigenes Passwort ändern (mind. 8 Zeichen). Passwörter werden nur als Hash gespeichert (PBKDF2-HMAC-SHA256, 600.000 Runden; ältere Hashes werden bei der nächsten Anmeldung umgestellt).
* Nach 5 Fehlversuchen ist der Benutzername 5 Minuten gesperrt (20 Fehlversuche je IP-Adresse; der Notfall-Admin ist nur von der Sperre je IP betroffen). Sitzungen laufen nach 12 h ohne Nutzung ab (`SESSION_HOURS`).
* **Änderungsprotokoll:** Anmeldungen, Fehlversuche und jede Änderung mit Benutzer und Zeit (Standard: die letzten 5000 Einträge, unter *Diagnose* einstellbar), Export als XML/TXT für Admins.
* Der letzte aktive Admin kann nicht gelöscht, gesperrt oder herabgestuft werden.
* Skripte/Programme können die API weiter mit HTTP-Basic-Anmeldung (`-u benutzer:passwort`) aufrufen. Im Browser zählt nur die Anmeldeseite: vom Browser gespeicherte Basic-Zugangsdaten (aus älteren Versionen) werden ignoriert, damit *Abmelden* wirkt und fremde Webseiten sie nicht ausnutzen können.
* **Notfall-Zugang:** `WEBUI_USER`/`WEBUI_PASSWORD` (Unraid-Vorlage, `docker-compose.yml`, `/etc/default/datacollector`) funktionieren immer als Admin, auch wenn die Domäne nicht erreichbar ist. Leer lassen, wenn nicht gebraucht. Ein geändertes Passwort ersetzt beim nächsten Start das alte, ein entferntes macht es ungültig (außer es wurde in der Oberfläche ein eigenes gesetzt oder es gibt keinen anderen Admin). Passwort vergessen ohne Notfall-Zugang:
  * Docker: `docker exec datacollector python -m app.auth set-password <benutzer> <neues-passwort>`
  * Raspberry Pi: `sudo -u datacollector env COLLECTOR_DB=/var/lib/datacollector/collector.db /opt/datacollector/venv/bin/python -m app.auth set-password <benutzer> <neues-passwort>` (im Ordner `/opt/datacollector`)
  * Windows: `Datencollector.exe --set-password <benutzer> <neues-passwort>` (beim Dienst als Administrator)
* Für den Zugriff aus dem Internet einen Reverse-Proxy mit HTTPS davorschalten (z. B. Nginx Proxy Manager/SWAG auf Unraid) oder HTTPS direkt einschalten (siehe *Sicherheit*).

### Anmeldung mit Domänenkonto (Active Directory)

Reiter **Benutzer → Anmeldung mit Domänenkonto**:

* **Domänencontroller** (z. B. `dc01.firma.local`), **Verschlüsselung** LDAPS (Port 636) oder STARTTLS (Port 389), **Domäne** `firma.local`, **Basis-DN** `DC=firma,DC=local`.
* **AD-Gruppen** für Admin, Bearbeiter und Betrachter eintragen (Name oder DN, verschachtelte Gruppen zählen mit). Wer in keiner Gruppe ist, kommt nicht hinein – außer unter *Ohne passende Gruppe* ist eine Rolle gewählt. Gesperrte AD-Konten werden abgewiesen.
* Mit **Anmeldung testen** prüfen, welche Rolle ein Benutzer bekommt und in welchen Gruppen er ist.
* Benutzer melden sich mit `benutzer`, `FIRMA\benutzer` oder `benutzer@firma.local` und ihrem Windows-Passwort an. Beim ersten Mal erscheinen sie in der Benutzerliste (Herkunft *Domäne*); die Rolle kommt bei jeder Anmeldung aus den Gruppen, zusätzliche Ansichten können dort freigegeben werden.
* Ein **Dienstkonto** ist nur nötig, wenn normale Benutzer das Verzeichnis nicht lesen dürfen oder bei OpenLDAP/anderen LDAP-Servern (dann Benutzerfilter z. B. `(uid={user})`).
* **Zertifikat:** Windows nutzt die Zertifikate des Systems (Firmen-CA per Gruppenrichtlinie). Unter Docker/Pi die Firmen-CA als PEM-Datei einbinden und `LDAP_CA_FILE=/data/firmen-ca.pem` setzen, oder im internen Netz „Zertifikat prüfen“ abschalten.
* **Sitzungen und Neuprüfung:** *Sitzung höchstens* (Standard 12 h) erzwingt eine neue Anmeldung; *Neuprüfung alle* (Standard 15 min, braucht das Dienstkonto) prüft jeden Domänenbenutzer mit Sitzung oder API-Token – gesperrt, abgelaufen oder aus den Gruppen entfernt: Sitzungen enden, Tokens gelten nicht mehr. Ist die Domäne nicht erreichbar, gelten sie noch die *Kulanzzeit* (Standard 24 h). Details im [Wiki](https://badfrog18.github.io/datacollector/users/).
* Lokale Benutzer funktionieren weiter (z. B. als Rückfallebene, falls der Domänencontroller ausfällt). Bevor die Domänen-Anmeldung aktiviert werden kann, muss es einen lokalen Admin oder den Notfall-Zugang geben.

## Benachrichtigung

Reiter **Benachrichtigung**: Kanäle anlegen (E-Mail/SMTP, Pushover, Telegram, ntfy, Gotify, Discord oder eine beliebige [Apprise-URL](https://github.com/caronc/apprise/wiki)) und mit *Testen* prüfen.
Ist eine gestartete Verbindung oder eine aktive Datenbank länger als die eingestellte Zeit (Standard 5 min) gestört oder ein Puffer über der Warnschwelle, kommt eine Meldung mit Fehlertext; optional eine Erinnerung alle x Stunden und eine Entwarnung, sobald es wieder läuft.
Die Sprache der Meldungen wird im selben Reiter unter *Sprache der Meldungen* eingestellt (unabhängig von der Sprache der Oberfläche).

**Grenzwert-Alarme:** im selben Reiter Regeln je Variable mit *über*, *unter*, *gleich*, *ungleich* oder *kein neuer Wert seit X min*, mit Hysterese, Verzögerung und optionalem Zeitfenster (z. B. „PV unter 50 W zwischen 10:00 und 16:00“). Meldung beim Kommen und mit Entwarnung beim Gehen. Details im [Wiki](https://badfrog18.github.io/datacollector/notifications/).

**Anomalie-Erkennung:** im selben Reiter lernt der Collector je Variable ein Tagesprofil (Median und Streuung der letzten 7–120 Tage, jeder Tag gleich, Werktag/Wochenende oder je Wochentag) und meldet ungewöhnliche Verläufe (Mittelwert je 15/30/60 min) oder zu viele Schaltspiele (z. B. Wärmepumpe taktet). Optional mit Bezugsvariable (Wert ÷ Bezug, z. B. PV-Leistung ÷ Einstrahlung), Profil-Ansicht und „Aus Datenbank anlernen“. Details im [Wiki](https://badfrog18.github.io/datacollector/notifications/#anomalie-erkennung).

## Dashboard, Berichte, Schnittstellen

* **Dashboard** (`/dashboard`): frei anordenbare Kacheln *Wert*, *Anzeige* (Gauge) und *Verlaufslinie*, Warngrenzen, mehrere Dashboards, für Betrachter freigebbar. Über HTTPS als App installierbar (PWA), alternativ die [Android-App](https://badfrog18.github.io/datacollector/android/). [Wiki](https://badfrog18.github.io/datacollector/dashboard/)
* **Berichte** (Reiter *Berichte*): Verbrauch der Zähler und Ø/Min/Max anderer Variablen als PDF/CSV, herunterladen oder zeitgesteuert an die Benachrichtigungskanäle (mit Anhang bei E-Mail, Telegram, ntfy, Pushover, Discord). [Wiki](https://badfrog18.github.io/datacollector/reports/)
* **Aufbewahrung und Verdichtung** (je Datenbank, Standard aus): Rohwerte N Tage, danach Mittelwerte (Zähler: Höchstwert), optional Stundenmittel und Löschen; läuft erst nach Vorschau und Bestätigung. [Wiki](https://badfrog18.github.io/datacollector/retention/)
* **REST-API und API-Tokens:** lesende API `/api/v1` (Werte, Verlauf, Verbrauch …), Tokens je Benutzer mit Umfang *nur lesen* / *lesen und ändern* und Ablauf, Swagger-Doku unter `/api-docs`. [Wiki](https://badfrog18.github.io/datacollector/api/)
* **MCP-Server** (`/mcp`): Claude Desktop, Claude Code & Co. fragen den Collector direkt („Wie viel hat die PV letzte Woche erzeugt?“); mit Schreib-Token auch Verbindungen und Variablen anlegen (Adressen werden vorher an der SPS geprüft), Variablen ändern oder deaktivieren, die SPS-Symboltabelle neu laden sowie Dashboards lesen und speichern. Lesend auch Überblick über alle Variablen einer Verbindung (`get_summary`: exaktes Min/Max mit Zeitpunkt, Mittel) und was in der Datenbank liegt (`list_stored_variables`). Kein Löschen, kein Schreiben auf Geräte. Einrichtung mit Beispiel im [Wiki](https://badfrog18.github.io/datacollector/mcp/).
* **Health und Prometheus:** `/health` (ok/degraded/fail, 503 bei fail), `/health?details=1` und `/metrics` mit Token (`MONITORING_TOKEN` oder Reiter *Diagnose*). `HEALTHCHECK_STRICT=1` macht den Docker-HEALTHCHECK streng. [Wiki](https://badfrog18.github.io/datacollector/monitoring/)
* **Fehler und Warnungen** (*Diagnose*): Log, das Neustarts und Updates übersteht, mit Filter, XML/TXT-Export und einstellbarer Aufbewahrung; auch über `GET /api/v1/log` und MCP `get_log`. [Wiki](https://badfrog18.github.io/datacollector/diagnostics/#fehler-und-warnungen)
* **Zusätzliches Sicherungsziel:** Sicherungen zusätzlich auf SMB, S3 oder WebDAV, standardmäßig AES-256-verschlüsselt (Passphrase in der Oberfläche oder `BACKUP_PASSPHRASE`). [Wiki](https://badfrog18.github.io/datacollector/backup/)
* **Eigene Gerätevorlagen:** *Als Vorlage speichern …* bei jeder Verbindung, Export/Import als JSON unter *Gerätevorlagen*. [Wiki](https://badfrog18.github.io/datacollector/connections/#eigene-geratevorlagen)

## Sprache

Die Weboberfläche gibt es auf Deutsch, Englisch, Französisch, Italienisch, Spanisch, Niederländisch, Polnisch und Tschechisch. Die Auswahl steht oben rechts im Benutzermenü und auf der Anmeldeseite.
* Beim ersten Aufruf wird die Sprache des Browsers genommen, sonst Deutsch.
* Mit Anmeldung wird die gewählte Sprache **pro Benutzer** gespeichert (auch für Betrachter und Domänenkonten) und gilt dann auf jedem Gerät.
* Namen von Verbindungen, Variablen, Datenbanken und Ansichten werden nie übersetzt. Fehlt eine Übersetzung, erscheint der englische und notfalls der deutsche Text.
* Das Windows-Programm zeigt Tray-Menü und Meldungsfenster in der Sprache von Windows.

**Weitere Sprache beisteuern:** `python tools/i18n_check.py --new sv` legt `app/static/lang/sv.json` mit den englischen Texten als Vorlage an. Links steht immer der deutsche Originaltext, rechts die Übersetzung; Platzhalter wie `{0}` müssen erhalten bleiben. `_name` ist der Name der Sprache in der Sprache selbst. Danach `python tools/i18n_check.py` laufen lassen und einen Pull Request schicken – die neue Sprache erscheint automatisch in der Auswahl. Wer neue Texte in die Oberfläche einbaut, trägt sie in allen Sprachdateien nach.

## Siemens S7: TIA-Portal-Einstellungen (S7-1214C G2)

* **S7CommPlus (empfohlen):** PUT/GET wird nicht gebraucht. Bei der G2 ist „Nur sichere PG/PC- und HMI-Kommunikation“ fest aktiv, deshalb TLS auf `auto` oder `an` lassen.
* Für symbolischen Zugriff im DB bei den Variablen „Erreichbar aus HMI/OPC UA/Web API“ angehakt lassen.
* Ist ein Zugriffsschutz/Passwort oder die lokale Benutzerverwaltung aktiv, Passwort (und ggf. Benutzer mit HMI-Zugriffsrecht) in der Verbindung eintragen.
* **Fallback PUT/GET:** In den CPU-Eigenschaften „Zugriff über PUT/GET-Kommunikation durch entfernten Partner erlauben“ aktivieren, betroffene DBs auf „nicht optimiert“ stellen, Verbindungstyp *Siemens S7 (PUT/GET, klassisch)*, Rack 0 / Slot 1.

Zertifikatsprüfung: Ohne CA-Datei bzw. Fingerprint merkt sich der Collector das TLS-Zertifikat der SPS beim ersten Verbinden (*Trust on first use*). Ändert es sich später oder meldet sich die SPS plötzlich ohne TLS, wird die Verbindung abgelehnt und die Fehlermeldung nennt den neuen Fingerprint. War die Änderung gewollt (neue SPS, neue Firmware), diesen Fingerprint im Feld *Zertifikat-Fingerprint* eintragen. Alternativ das exportierte SPS-Zertifikat in den Datenordner legen (`/mnt/user/appdata/datacollector/`) und `/data/<datei>.pem` als CA eintragen.

## Modbus TCP

* Verbindung: IP, Port (502), Unit-ID, Byte-/Wortreihenfolge für 32/64-Bit-Werte (meist ABCD, z. B. SMA/Fronius; manche Geräte CDAB).
* **Adressierung:** „0-basiert“ = Adresse wie im Protokoll. Zählt das Handbuch ab 1 („Register 1“ = erstes Register), „1-basiert“ wählen. Bei der alten Schreibweise 30001/40001 (3 = Input-, 4 = Holding-Register) die führende Ziffer weglassen und über den *Registertyp* wählen, also 40001 → Holding Register, Adresse 1, 1-basiert.
  Ausnahme: SunSpec-Geräte (Fronius, SolarEdge) und SMA verwenden echte Registernummern wie 40071 oder 30775 – diese direkt mit „0-basiert“ eintragen (die Gerätevorlagen machen das automatisch).
* Variable: Registertyp (Holding FC3, Input FC4, Coil FC1, diskreter Eingang FC2), Adresse, Datentyp (INT16 … FLOAT64, BOOL, STRING). BOOL aus Register: Bit 0–15 angeben. Reihenfolge und Unit-ID lassen sich pro Variable überschreiben.
* Benachbarte Register werden automatisch in einer Anfrage gelesen (max. 120). Lehnt das Gerät einen Block ab, wird einzeln gelesen; klappt das dauerhaft nur einzeln (z. B. KEBA), merkt sich der Collector das.

## Modbus-Gerätevorlagen

Bei Modbus TCP und Modbus RTU kann in der Verbindung eine **Gerätevorlage** gewählt werden. Danach listet **Variablen suchen** die passenden Register mit Datentyp und Faktor; einfach anhaken und übernehmen.

| Vorlage | Unit-ID | Hinweise |
|---|---|---|
| SMA Wechselrichter | 3 | Modbus im Gerät (Sunny Portal/Weboberfläche) einschalten. Nachts liefert SMA „ungültig“ (NaN) – diese Werte werden nicht geschrieben. |
| Fronius (SunSpec Float) | 1 | In der Weboberfläche des Wechselrichters unter *Modbus* (Gen24: *Kommunikation → Modbus*) „Datenexport über Modbus: TCP“ und **SunSpec Model Type: float** einstellen. Adressierung 0-basiert. |
| Fronius Smart Meter | 200 | Zähler am Fronius-Wechselrichter, abgefragt über dessen IP (Float, Modell 213). |
| SolarEdge / SunSpec Int+SF | 1 | Für SolarEdge und andere SunSpec-Geräte mit Ganzzahl + Skalierungsfaktor (Modell 101–103). |
| Eastron SDM630/SDM120/SDM72 | 1 | Stromzähler, meist am RS485-Bus. |
| KEBA P30 x-Serie / P40 | 255 | Wallbox, siehe Abschnitt KEBA. |
| Alfen Eve | 1 | Wallbox. In ACE Service Installer „Active Load Balancing → Modbus TCP“ aktivieren. Ladestatus als Text (z. B. `C2` = lädt). |
| Phoenix Contact / Wallbe | 255 | Wallbox-Controller EV-CC/EM-CP-PP-ETH (auch Wallbe Eco/Pro). Modbus per DIP-Schalter bzw. Weboberfläche aktivieren. |
| Webasto Unite / Vestel EVC04 | 255 | Modbus in der Weboberfläche (Load Management → Modbus TCP) aktivieren. |
| Webasto Next | 255 | Modbus in der App/Weboberfläche aktivieren. |
| Mennekes AMTRON Compact 2.0s | 50 | Modbus TCP in der Weboberfläche aktivieren. |
| Huawei SUN2000 | 1 | Über SDongle/Smart Dongle. Netz-/Akkuwerte nur mit Smart Meter bzw. LUNA2000. |
| Kostal Plenticore / plus / G3 | 71 | **Port 1502**, Wortreihenfolge ab Werk CDAB. |
| Victron GX | 100 | Modbus TCP im GX-Gerät einschalten. |
| Sungrow SH-Hybrid | 1 | 32-Bit-Werte mit niederwertigem Wort zuerst. |
| SolaX X1/X3 Hybrid G3/G4 | 1 | Input-Register. G5/G6 und X1-Mini weichen ab. |
| GoodWe ET/EH/BT/BH | 247 | Nur mit LAN-Modul bzw. Firmware mit Modbus TCP. |
| Growatt (V1.24) | 1 | Meist RS485 über Modbus RTU. |
| Lambda EU-L | 1 | Erstes Modul (Wärmepumpe, Boiler, Heizkreis 1). |
| iDM Navigator 2.0 | 1 | Modbus TCP im Navigator freischalten. |
| Stiebel Eltron WPM über ISG | 1 | ISG web/plus nötig; nicht für Lüftungsgeräte (LWZ). |
| Nibe S-Serie | 1 | Eingebautes Modbus TCP. |

Die Vorlagen ab Huawei sind nach Herstellerdoku erstellt und noch nicht an echter Hardware getestet (📄 in [GERAETE.md](GERAETE.md)).

Eigene Variablen können zwei neue Felder nutzen: **Skalierungsregister (SunSpec)** – Wert = Rohwert × 10^SF – und **Ungültiger Rohwert** (z. B. `0x8000`), der dann nicht geschrieben wird.

## Modbus RTU (RS485)

* **Seriell:** USB-RS485-Adapter, Schnittstelle z. B. `/dev/ttyUSB0` (Linux/Pi/Docker) oder `COM3` (Windows); Baudrate, Parität, Stoppbits laut Gerät. Es sind nur Gerätenamen erlaubt, keine Adressen wie `socket://` oder `rfc2217://`.
* **RTU über TCP:** für Gateways (z. B. Waveshare, USR), die RTU-Telegramme unverändert über TCP weitergeben. (Gateways, die auf Modbus TCP übersetzen, einfach als *Modbus TCP* anlegen.)
* Mehrere Geräte am selben Bus: eine Verbindung anlegen und bei den Variablen die **Unit-ID abweichend** setzen. Mehrere Verbindungen auf derselben Schnittstelle sind auch möglich – sie teilen sich den Anschluss und fragen nacheinander ab.
* **Docker/Unraid:** den Adapter an den Container durchreichen. In der Unraid-Vorlage „Add another Path, Port, Variable, Label or Device“ → *Device* → `/dev/ttyUSB0`. Am besten den stabilen Pfad `/dev/serial/by-id/…` verwenden.
* **Raspberry Pi:** das Installationsskript fügt den Dienstbenutzer der Gruppe `dialout` hinzu.

## MQTT

* Der Collector **abonniert** Topics und merkt sich die letzte Nachricht. Pro Abfrageintervall wird dieser Wert geschrieben. Mit „MQTT-Werte schreiben: nur neue Nachrichten“ wird nur geschrieben, wenn seit dem letzten Zyklus etwas Neues kam.
* Variable: Topic (Wildcards `+`/`#` erlaubt, dann zählt die neueste passende Nachricht), optional JSON-Pfad (`ENERGY.Power`, `sensors[0].value`), Datentyp auto/zahl/bool/text. `ON/OFF`, `true/false`, `ein/aus` werden zu bool.
* **Variablen suchen** lauscht 5 s auf dem Topic-Filter der Verbindung (Standard `#`) und listet alle Topics bzw. JSON-Felder mit aktuellem Wert zum Anhaken.
* „Max. Alter“ verhindert, dass alte (z. B. retained) Werte endlos weitergeschrieben werden, wenn ein Gerät offline ist.
* TLS: Broker-Zertifikat wird geprüft. Bei eigener CA/selbstsigniertem Broker die CA als PEM in den Datenordner legen und unter *CA-Zertifikat* eintragen (z. B. `/data/mqtt-ca.pem`).
* Grenzen je Verbindung: 64 MB und 50 000 Topics im Speicher (danach fallen die ältesten Nachrichten weg, direkt abonnierte Topics bleiben), Nachrichten über 4 MB werden nicht ausgewertet.

## OPC UA

* Endpoint-URL, z. B. `opc.tcp://192.168.178.20:4840`. Variablen per NodeId, z. B. `ns=3;s="DB_Daten"."Leistung"` (Siemens) oder `ns=2;i=1001`.
* **Variablen suchen** durchsucht den Adressraum ab dem Objects-Ordner (oder ab „Suchen ab NodeId“, max. 3000 Variablen).
* Security: `None` oder `Basic256Sha256` / `Aes128_Sha256_RsaOaep` / `Aes256_Sha256_RsaPss` mit *Sign* bzw. *SignAndEncrypt*; Benutzer/Passwort oder anonym.
* Bei Security ≠ None erzeugt der Collector ein eigenes Client-Zertifikat (`/data/opcua/client_cert.der`, unter Windows im Datenordner). Viele Server (z. B. S7-1500, KEPServer) lehnen es beim ersten Mal ab – dann im Server unter „abgelehnte Zertifikate“ als vertrauenswürdig markieren.
* Das Zertifikat des Servers wird dabei beim ersten Verbinden gemerkt und muss danach gleich bleiben. Nach einem gewollten Wechsel den neuen Fingerprint (steht in der Fehlermeldung) ins Feld *Zertifikat-Fingerprint* eintragen.
* Alle Werte einer Verbindung werden in einer Anfrage gelesen; einzelne fehlerhafte Knoten (z. B. `BadNodeIdUnknown`) blockieren die anderen nicht.

## KNX

Verbindungstyp **KNX (KNXnet/IP)** über eine KNX-IP-Schnittstelle oder einen KNX-IP-Router:
* **Verbindungsart:** *Tunneling (UDP)* für die meisten IP-Schnittstellen (MDT, Weinzierl, Gira, Siemens …), *Tunneling (TCP)* für neuere Schnittstellen und KNX Secure, *Routing (Multicast)* für IP-Router, *Automatisch* sucht eine Schnittstelle im Netz. Unter Docker braucht Routing und die automatische Suche das Netzwerk `host`; Tunneling geht auch im normalen Bridge-Netz.
* **Unraid/Docker (Bridge-Netz):** Verbindungsart *Tunneling (UDP)* und die IP der Schnittstelle eintragen. Der NAT-Modus (Route Back) wird im Container automatisch eingeschaltet, damit die Schnittstelle ihre Antworten an die Unraid-IP schickt. Die automatische Suche per Multicast funktioniert im Bridge-Netz nicht; ist bei *Automatisch* eine IP eingetragen, wird direkt per Tunneling verbunden. Ältere Schnittstellen (z. B. MDT SCN-IP000.03) haben nur einen Tunnel: ist er durch ETS, Visualisierung oder Home Assistant belegt, lehnt die Schnittstelle ab.
* **Variablen:** Gruppenadresse (z. B. `1/2/3`) und Datenpunkttyp (DPT) wie in der ETS, z. B. 9.001 Temperatur, 14.056 Leistung, 13.013 Energie kWh, 1.001 Schalten. *auto* rät nur aus der Telegrammlänge, besser den DPT angeben.
* Der Collector **hört alle Gruppentelegramme mit** und schreibt je Zyklus den letzten Wert (oder nur bei neuen Telegrammen). *Leseanfragen senden*: „nur beim Start“ (Standard) holt fehlende Werte einmal ab, „jeder Zyklus“ fragt regelmäßig (Bus-Last beachten, Intervall nicht zu kurz). Antworten kommen nur von Objekten mit gesetztem Lese-Flag.
* **ETS-Import** (Knopf bei der KNX-Verbindung): ETS-Projektdatei `.knxproj` (ETS 5/6, auch mit Projektpasswort) oder Gruppenadressen-Export der ETS als XML oder CSV auswählen. Alle Gruppenadressen erscheinen mit Namen (Umlaute bleiben), nach Haupt- und Mittelgruppe sortiert und mit dem DPT aus der ETS; Filter eingeben, gewünschte anhaken (oder mit dem Häkchen vor einer Haupt-/Mittelgruppe die ganze Gruppe; Gruppen lassen sich auf- und zuklappen, *Alle*/*Keine* gelten für die gefilterte Liste), *Ausgewählte übernehmen*. Die Datei wird nur gelesen und nicht gespeichert (max. 60 MB; Zip-Bomben und präparierte XML-Dateien werden abgewiesen). Ist ein DPT nicht in der Auswahlliste, wird der nächstliegende bzw. *auto* gesetzt – dann bitte prüfen.
* **Suchen** hört 20 s am Bus mit und listet alle gesehenen Gruppenadressen mit Wert und vermutetem DPT zum Übernehmen.
* **KNX IP Secure:** Keyring (`.knxkeys`) aus der ETS exportieren, in den Datenordner legen (z. B. `/data/haus.knxkeys`) und Pfad + Keyring-Passwort eintragen.
* Es wird nie auf den Bus geschrieben, nur gelesen (Leseanfragen, max. 20 Telegramme/s).

## Fronius

Zwei Wege, je nach Geschmack auch beide gleichzeitig:
* **Fronius (Solar API):** nur IP eintragen, nichts am Wechselrichter einstellen. **Variablen suchen** listet Leistungsfluss (`powerflow.Site.P_PV`, `P_Grid` (negativ = Einspeisung), `P_Load`, `P_Akku`), Wechselrichter- (`inverter.PAC.Value`, …), Smart-Meter- (`meter.0.…`) und Speicherwerte. Nachts fehlende Werte werden nicht geschrieben.
* **Modbus TCP** mit den Vorlagen *Fronius (SunSpec Float)* und *Fronius Smart Meter* (Unit-ID 200). Am Wechselrichter muss Modbus TCP aktiviert und *float* eingestellt sein.

## KEBA-Wallbox

* **KEBA Wallbox (UDP)** für P20/P30 c- und x-Serie: IP eintragen. Bei der c-Serie muss DIP-Schalter **DSW1.3 auf ON** stehen. Werte: Ladeleistung `P`, Energie der Ladung `E pres`, Zählerstand `E total` (kWh), Ströme, Spannungen, Ladezustand.
* Die KEBA antwortet immer an **UDP-Port 7090** – der Collector muss diesen Port empfangen können. Unter Docker/Unraid also Netzwerktyp *Host* verwenden oder `7090/udp` freigeben. Läuft auf demselben Rechner schon **evcc** mit der KEBA, ist der Port belegt: dann die Werte einfach über die **evcc**-Verbindung lesen.
* **P30 x-Serie (ab Software 1.11) und P40:** alternativ über **Modbus TCP** mit der Vorlage *KEBA P30 x-Serie / P40* (Modbus in der Weboberfläche der Wallbox aktivieren). UDP und Modbus nicht gleichzeitig verwenden. Die KEBA liefert nur einen Wert pro Anfrage – der Collector erkennt das und fragt automatisch einzeln ab.

## Weitere Wallboxen

* **go-e Charger** (Typ *go-e Charger*): IP eintragen und in der go-e-App unter *Internet → Erweiterte Einstellungen* die **lokale HTTP-API v2** aktivieren (ältere Geräte: API v1, wird automatisch erkannt). Werte: Ladeleistung gesamt und je Phase, Ströme, Spannungen, Energie der Ladung, Zählerstand, Status.
* **openWB:** liest man am einfachsten über **MQTT** (Broker = IP der openWB, Port 1883). openWB 2.x: z. B. `openWB/chargepoint/<Nr>/get/power` (W), `openWB/chargepoint/<Nr>/get/imported` (Wh); openWB 1.9: `openWB/lp/1/W`, `openWB/lp/1/kWhCounter`.
* **ABL eMH** spricht Modbus ASCII über RS485, das wird nicht direkt unterstützt. Wer die ABL mit **evcc** steuert, liest die Werte über die evcc-Verbindung. Das gilt genauso für alle anderen Wallboxen, die evcc kennt.
* **Easee** hat nur eine Cloud-API und ist deshalb nicht eingebaut.

## evcc

* evcc-URL eintragen (z. B. `http://192.168.178.60:7070`). **Variablen suchen** listet PV-, Netz-, Haus- und Akkuleistung sowie alle Ladepunkte (`loadpoints[0].chargePower`, `loadpoints[0].chargedEnergy`, …).

## Stromzähler (Lesekopf)

**USB-Lesekopf / TCP (Typ „Stromzähler (SML/D0-Lesekopf)“)**
* Protokoll **SML** (die meisten modernen Zähler: eHZ, ISKRA MT175/MT631, EasyMeter, Logarex, Holley) – 9600 Baud 8N1. Am Zähler ggf. die PIN eingeben und „InF on“ setzen, sonst fehlen Leistung und Nachkommastellen.
* Protokoll **D0 / IEC 62056-21** (ältere Zähler mit Textausgabe) – oft 300 Baud 7E1 mit Abfrage `/?!`.
* Anschluss seriell (nur Gerätename wie `/dev/ttyUSB0` oder `COM4`) oder **TCP** (ser2net, WLAN-Leseköpfe im Transparent-/Bridge-Modus).
* Variable = OBIS-Kennzahl, z. B. `1-0:1.8.0` (Bezug), `1-0:2.8.0` (Einspeisung), `1-0:16.7.0` (aktuelle Leistung). **Variablen suchen** zeigt alle Werte des Zählers mit Einheit. SML liefert Zählerstände meist in **Wh** (Faktor 0,001 für kWh; dann im Zähler-Abschnitt der Variable die Einheit auf kWh ändern). Zählerstände werden beim Suchen gleich als Zähler vorbelegt (siehe *Zähler*).

**WLAN-Lesekopf mit Tasmota (Typ „Stromzähler (WLAN-Lesekopf, Tasmota)“)**
* Für Hichi, bitShake, Volkszähler-WiFi u. a. mit Tasmota-SML-Skript. IP eintragen, **Variablen suchen** listet die Werte aus dem Skript (z. B. `MT681.Total_in`, `MT681.Power_cur`).

## Wasser-/Gaszähler (AI-on-the-Edge)

* Für [AI-on-the-Edge-Device](https://github.com/jomjol/AI-on-the-edge-device) auf einer ESP32-CAM. IP eintragen, **Variablen suchen** bietet Zählerstand, Verbrauch pro Minute, Rohwert und vorherigen Wert an.
* Werte mit Lesefehler (z. B. „Rate too high“ oder nicht erkannte Ziffern) werden nicht geschrieben – in der Datenbank landen nur plausible Zählerstände.
* Der Zählerstand wird beim Suchen gleich als **Zähler** (Wasser, m³) vorbelegt; für Gas im Variablen-Dialog die Zählerart ändern. Dann gibt es Tages-/Monats-/Jahresverbrauch als Balken (siehe *Zähler*).
* Abfrageintervall ruhig auf die Erkennungsrunde des Geräts abstimmen (meist 5 Minuten = 300 s).

## HTTP/REST (JSON)

Universeller Adapter für alles, was Werte als JSON über HTTP liefert (Wechselrichter-APIs, Wallboxen, eigene Skripte).
* **Basis-URL**, z. B. `http://192.168.178.30/api/v1/data`; Methode GET oder POST (mit Body); Anmeldung keine/Basic/Digest/Bearer-Token; zusätzliche Header (z. B. `X-Api-Key: …`; Werte werden als `********` angezeigt, bei Adressänderung neu eingeben).
* Pro Variable: optionaler **Pfad** (wird an die Basis-URL angehängt oder ist eine eigene volle URL) und **JSON-Pfad** wie `data.power` oder `sensors[0].value`. Liefert die URL nur eine Zahl (kein JSON), JSON-Pfad leer lassen.
* Jede verschiedene URL wird pro Zyklus nur einmal abgerufen. **Variablen suchen** listet alle Werte der Basis-URL.
* Die Header `X-Forwarded-For`, `X-Forwarded-Proto` und `Forwarded` sind nicht erlaubt; eine Antwort darf höchstens 32 MB groß sein.

## Shelly

* Nur IP-Adresse eintragen, die Generation wird automatisch erkannt (Gen1 über `/status`, Gen2/Gen3/Gen4 über `/rpc/Shelly.GetStatus`).
* Mit Passwortschutz: Gen1 Benutzer + Passwort wie im Gerät, Gen2+ nur das Passwort (Benutzer ist immer `admin`, Digest-Anmeldung).
* Werte z. B. `switch:0.apower`, `switch:0.aenergy.total`, `em:0.total_act_power` (Gen2+) oder `meters[0].power`, `relays[0].ison` (Gen1). Am einfachsten über **Variablen suchen**.

## Tasmota

* IP-Adresse; Benutzer/Passwort nur, wenn in Tasmota ein Web-Passwort gesetzt ist (Benutzer Standard `admin`).
* Gelesen wird `Status 0`; Werte z. B. `StatusSNS.ENERGY.Power`, `StatusSNS.ENERGY.Total`, `StatusSTS.POWER` (ON/OFF wird zu 1/0).

## Home Assistant

* URL, z. B. `http://192.168.178.60:8123`, und ein **Langzeit-Zugriffstoken** (in Home Assistant: Profil → Sicherheit → Langlebige Zugriffstoken).
* Variable = Entität (`sensor.pv_leistung`), optional ein Attribut (`current_temperature`). Zustände `unavailable`/`unknown` werden übersprungen (nichts geschrieben), `on`/`off` wird zu 1/0.
* Alle Entitäten werden pro Zyklus mit einer Anfrage gelesen. **Variablen suchen** listet alle Entitäten mit aktuellem Wert.

## IP-Symcon

* URL mit Port, z. B. `http://192.168.178.40:3777`. Anmeldung über die JSON-RPC-API: Benutzer = **Lizenz-E-Mail**, Passwort = **Fernzugriff-Passwort** (Kern-Instanzen → Fernzugriff).
* Variable = Objekt-ID (z. B. `12345`). Alle Variablen werden gesammelt in einer Anfrage gelesen.
* **Variablen suchen** listet alle Variablen mit Ort im Objektbaum (max. 2000); mit „Suchen ab Objekt-ID“ nur unterhalb einer Kategorie.

## Creality-3D-Drucker

* Für Drucker mit Creality OS (**K2 Pro**, K2 Plus, K1, K1 Max, Hi …): nur die IP-Adresse eintragen (WebSocket Port 9999, ohne Anmeldung). Liest Temperaturen Ist/Soll, Druckstatus, Fortschritt, Restzeit, Dateiname, Schicht, Lüfter, Fehler; **Variablen suchen** listet alle Werte. Nur lesen, keine Steuerung.
* Am echten K2 Pro bestätigt, andere Modelle ungetestet (siehe `GERAETE.md`).

## BACnet/IP

Gebäudeleittechnik (Heizung, Lüftung, Klima, Zähler). Objekte als `analog-input,1` oder kurz `AI1`, Eigenschaft standardmäßig `present-value`. Gebündeltes Lesen per ReadPropertyMultiple, Geräte-Instanz per Who-Is, Geräte hinter BACnet-Router über `Netz:MAC`. *Variablen suchen* liest die Objektliste. Funktioniert im Docker-Bridge-Netz. Details im [Wiki](https://badfrog18.github.io/datacollector/connections/bacnet/).

## EtherNet/IP

Allen-Bradley ControlLogix/CompactLogix/Micro800 mit symbolischen Tags (Tag-Liste durchsuchen), Omron NJ/NX über veröffentlichte Netzwerkvariablen und CIP-Objekt-Attribute beliebiger Geräte als `@Klasse/Instanz/Attribut`. TCP 44818. Details im [Wiki](https://badfrog18.github.io/datacollector/connections/ethernetip/).

## SNMP

* v1, v2c (Community) und v3 (Benutzer, SHA/SHA-256/SHA-512/MD5, AES/DES).
* Variable = OID, nur als Zahlen (keine Namen wie `sysUpTime.0`), z. B. `1.3.6.1.2.1.1.3.0` (Laufzeit), `1.3.6.1.2.1.2.2.1.10.1` (empfangene Bytes Port 1), USV-MIB: `1.3.6.1.2.1.33.1.2.4.0` (Akkuladung %).
* **Variablen suchen** (Standard „Erkannte Messwerte“) liest das Gerät aus und zeigt nur brauchbare Werte, nach Gruppen sortiert und filterbar:
  * **System:** Laufzeit, Name, Beschreibung; bei Linux-Geräten (Router wie UniFi, NAS, Raspberry Pi) Systemlast, CPU-Leerlauf, RAM.
  * **Ports** mit Namen und Beschreibung (z. B. „eth8 (WAN)“), verbundene zuerst: Empfangen/Gesendet als **Datenrate in bit/s**, Gesamtzähler, Status, Geschwindigkeit, Fehler.
  * **CPU, Speicher, Datenträger** (HOST-RESOURCES-MIB), **Temperaturen** (LM-SENSORS), **USV** (UPS-MIB: Ladung, Restlaufzeit, Last, Netz/Batterie), **Synology** (Status, Temperaturen).
  * „Alle OIDs ab Start-OID“ listet weiterhin den rohen Baum (max. 3000), aber ohne Routing-, ARP- und Verbindungstabellen.
* **Auswertung „Änderung pro Sekunde“** je Variable macht aus einem Zähler eine Rate (Bytes/s; mit Faktor 8 Bit/s). Zählerüberlauf wird ausgeglichen, nach einem Geräteneustart wird ein Wert ausgelassen statt einen falschen Sprung zu schreiben.

## SQL als Quelle

Zusätzlich können MSSQL/MariaDB/PostgreSQL auch als **Verbindung** (Quelle) angelegt werden: jede Variable ist eine `SELECT`-Abfrage, die erste Zeile wird gelesen (mehrere Spalten = mehrere Felder). Erlaubt ist nur eine einzelne Leseabfrage (`SELECT`/`WITH`, kein `;`, keine Befehle wie `EXEC`, `INTO`, `DELETE`); PostgreSQL und MariaDB werden zusätzlich im Nur-Lese-Modus verbunden, die Transaktion wird immer zurückgerollt. Trotzdem gilt: **einen Datenbank-Benutzer nur mit Leserechten verwenden** (MSSQL z. B. `db_datareader`), denn die Prüfung ist nur eine Hilfe gegen Versehen. Nicht eindeutig lesbare Abfragen werden abgelehnt (bei MariaDB/MySQL in Texten `''` statt `\'` schreiben). SQL-Quellen kann nur ein **Admin** anlegen, ändern und durchsuchen.

## Raspberry Pi / Linux

Voraussetzung: **Raspberry Pi OS 64-Bit** (Bookworm oder neuer, Pi 3/4/5) bzw. Debian/Ubuntu mit Python ≥ 3.11.

**Variante A – ohne Docker (empfohlen auf dem Pi):**
```
curl -fsSL https://raw.githubusercontent.com/badfrog18/datacollector/main/linux/install.sh | sudo bash
```
* installiert nach `/opt/datacollector`, Daten in `/var/lib/datacollector`, läuft als systemd-Dienst `datacollector` unter eigenem Benutzer
* WebUI: `http://<pi-ip>:8090` (ersten Admin im Reiter *Benutzer* anlegen), Betrachter: `http://<pi-ip>:8090/ansicht`
* Einstellungen (Port, Zeitzone, Notfall-Passwort): `/etc/default/datacollector`, danach `sudo systemctl restart datacollector`
* **Update:** denselben Befehl erneut ausführen (Konfiguration bleibt erhalten)
* Log: `journalctl -u datacollector -f`; Deinstallation: `sudo bash /opt/datacollector/uninstall.sh`

**Variante B – mit Docker:** Das Image `ghcr.io/badfrog18/datacollector:latest` gibt es auch für arm64:
```
docker run -d --name datacollector --restart unless-stopped -p 8090:8080 -v /opt/datacollector-data:/data ghcr.io/badfrog18/datacollector:latest
```

32-Bit-Systeme (armv7) werden nicht offiziell unterstützt, weil dort für einige Datenbanktreiber keine fertigen Pakete existieren.

## Windows-11-Programm (ohne Docker)

`Datencollector.exe` ist dasselbe Programm als eigenes Windows-Fenster – kein Browser, kein Docker.

* **Download:** auf GitHub unter *Releases* (bzw. bei jedem Build unter *Actions → Windows-Programm bauen → Artifacts*).
* Starten per Doppelklick. Die Oberfläche öffnet sich in einem eigenen Fenster (Edge WebView2, in Windows 11 enthalten).
* **Fenster schließen = weiter im Infobereich** (Symbol rechts unten), das Sammeln läuft weiter. Beenden: Rechtsklick auf das Symbol → *Beenden*.
* Tray-Menü: *Öffnen*, *Mit Windows starten* (Autostart, startet minimiert), *Als Windows-Dienst einrichten …*, *Datenordner öffnen*, *Beenden*.
* Daten und Log: `%LOCALAPPDATA%\Datencollector` (`collector.db`, `datacollector.log`). Eine Konfiguration aus dem Docker-Container lässt sich über *Sicherung → Export/Import* übernehmen (Passwörter danach neu eintragen).
* Der interne Server lauscht nur auf `127.0.0.1` und ist im Netzwerk nicht sichtbar. Das eigene Fenster ist automatisch als Admin angemeldet.
* **Web-Zugang im Netzwerk** (z. B. für Betrachter im Browser): Reiter *Benutzer → Web-Zugang im Netzwerk* einschalten und Port wählen (Standard 8090), dann das Programm bzw. den Dienst neu starten. Erreichbar unter `http://<rechner>:<port>`, Betrachter unter `/ansicht`. Geht erst, wenn mindestens ein Admin-Benutzer existiert. Die Windows-Firewall-Regel dazu steht in der Oberfläche (`netsh advfirewall firewall add rule …`, als Administrator).
* Parameter: `--minimized` (im Tray starten), `--no-window` (nur Collector ohne Fenster), `--data <Ordner>`, `--port <Nr>` (interner Port, Standard 8091), `--set-password <benutzer> <passwort>` (Notfall: Admin anlegen bzw. Passwort zurücksetzen).
* **Windows Server / Dauerbetrieb ohne Anmeldung:** Tray-Menü → *Als Windows-Dienst einrichten …* (fragt nach Administratorrechten) oder in einer Admin-Konsole `Datencollector.exe --service-install`. Der Dienst „Datencollector“ startet automatisch mit Windows, läuft ohne angemeldeten Benutzer und wird nach Abstürzen neu gestartet. Die bisherige Konfiguration wird übernommen; Daten danach in `%ProgramData%\Datencollector`. Zur Bedienung einfach `Datencollector.exe` öffnen – das Fenster verbindet sich mit dem Dienst (beim Dienst mit Anmeldung, sobald Benutzer angelegt sind). Für den Browser-Zugang im Netzwerk die Einstellung *Web-Zugang im Netzwerk* (siehe oben) verwenden und den Dienst neu starten. Entfernen: Tray-Menü oder `--service-remove`.
* **Domäne / Dienstkonto:** Standard ist LocalSystem. Für Zugriff auf Netzwerkressourcen bzw. MSSQL mit Windows-Anmeldung unter einem Domänenkonto installieren: `Datencollector.exe --service-install --service-user FIRMA\svc-collector --service-password ...` oder mit gMSA: `--service-user FIRMA\gmsa-collector$` (ohne Passwort). Das Recht „Als Dienst anmelden“ und Schreibrechte auf den Datenordner werden automatisch gesetzt.
* **MSSQL mit Windows-Anmeldung:** In der Datenbank (Ziel oder Quelle) „Anmeldung: Windows (Konto des Programms/Dienstes)“ wählen – dann wird das Konto verwendet, unter dem der Collector läuft (z. B. das Dienstkonto bzw. bei LocalSystem das Computerkonto `FIRMA\SERVER$`). Alternativ „Windows-Benutzer“ mit `FIRMA\benutzer` und Passwort.
* Windows SmartScreen warnt beim ersten Start, weil die EXE nicht signiert ist: *Weitere Informationen → Trotzdem ausführen*.
* Selbst bauen: Python 3.12 installieren, dann `powershell -ExecutionPolicy Bypass -File windows\build.ps1`.

## Neuen Verbindungstyp hinzufügen

Datei `app/plugins/meintyp.py` anlegen:

```python
from .base import ConnectionPlugin, Field

class MeinTyp(ConnectionPlugin):
    type_id = "meintyp"
    label = "Mein Gerät"
    connection_fields = [Field("host", "IP-Adresse", required=True)]
    variable_fields = [Field("register", "Register", "number", required=True)]

    def connect(self): ...            # self.params enthält die Verbindungsfelder
    def disconnect(self): ...
    def read(self, variables):        # jede Variable: {"id", "name", <variable_fields>}
        return {v["id"]: 42 for v in variables}
```

`read()` liefert pro Variable einen Wert oder eine Exception; fehlt eine Variable im Ergebnis, wird für sie in diesem Zyklus nichts geschrieben. Optional `supports_browse = True` und `browse()` für „Variablen suchen“, `validate_variable(params)` zum Prüfen beim Speichern und `endpoint()`/`transport`/`default_port` für *Verbindung testen*.

Image neu bauen, fertig – Formulare in der WebUI entstehen automatisch aus `connection_fields`/`variable_fields`.

## Updates

Der Collector fragt alle 12 Stunden bei GitHub nach der neuesten Version (nur die Versionsnummer, es werden keine Daten über die Installation gesendet). Ist eine neuere da, erscheint für Admins oben ein Hinweis, im Log eine Meldung und, falls eingerichtet, eine Benachrichtigung. Einstellungen und *Jetzt suchen* im Reiter **Sicherung → Updates**; ganz abschalten mit der Umgebungsvariable `UPDATE_CHECK=0`.
* **Windows (Programm und Dienst):** *Jetzt installieren* lädt `Datencollector.exe` aus dem GitHub-Release, prüft sie gegen `SHA256SUMS.txt` desselben Releases, tauscht die EXE aus und startet neu (der Dienst wird von Windows automatisch neu gestartet). Bei falscher Prüfsumme wird nichts geändert. Die alte Version bleibt bis zum nächsten Start als `Datencollector.exe.old` liegen.
* **Docker/Unraid:** nur Hinweis, das Update läuft wie gewohnt über Unraid (*Nach Updates suchen → Update anwenden*).
* **Raspberry Pi/Linux:** nur Hinweis; Update mit demselben Befehl wie die Installation (`curl … install.sh | sudo bash`), Daten bleiben erhalten. Der Dienst selbst hat absichtlich keine Rechte, sich auszutauschen.

## Sicherheit

* **Anmeldung immer aktiv**, Rollen werden bei jedem Aufruf im Server geprüft (siehe *Benutzer und Anmeldung*).
* **Passwörter und Tokens** von Geräten und Datenbanken zeigt die Oberfläche nie an (`********`). Wird die Adresse, der Port oder die Verschlüsselung einer Verbindung geändert, muss das Passwort neu eingegeben werden – so kann niemand eine Verbindung auf einen eigenen Rechner umbiegen und sich das gespeicherte Passwort schicken lassen.
  Das gilt auch beim Wechsel des Typs und für Zugangsdaten, die in Adressen oder im Body einer HTTP-Verbindung stehen.
* **Export** (*Sicherung*) enthält keine Passwörter, Tokens und HTTP-Header. Nach einem Import diese neu eintragen.
* **Konfig-Sicherungen** enthalten dagegen Passwörter/Tokens und Passwort-Hashes (ohne Sitzungen), damit das Wiederherstellen vollständig ist. Nur Admins dürfen sie herunterladen, hochladen und einspielen; Dateien 0600, Ordner 0700. Hochgeladene Dateien werden vorher geprüft (SQLite, Integrität, Tabellen, keine Trigger/Views, Version). Sicherungsordner bzw. Freigabe entsprechend schützen.
* **API-Tokens** nur als SHA-256 gespeichert, höchstens mit den Rechten ihres Benutzers; mit Token gesperrt: Benutzer/Tokens verwalten, eigenes Passwort, Sicherungen herunterladen/hochladen/wiederherstellen. Lese-Tokens lösen keine Tests aus. Anmeldung/Einrichtung nehmen höchstens 64 KB an.
* **Formeln** werden mit einem eigenen Parser ausgewertet, nie mit `eval`.
* **Sprachdateien** sind reine Daten: Übersetzungen werden nur als Text eingesetzt (nie als HTML), der Sprachcode wird streng geprüft (keine Pfade).
* Schutz gegen Fremdseiten-Angriffe (CSRF: eigener Kopf + Origin-Prüfung), Sicherheits-Header (CSP, `X-Frame-Options`). Optional `ALLOWED_HOSTS=collector.firma.local,192.168.178.60` – dann werden nur diese Hostnamen angenommen.
* **HTTPS:** Docker/Pi mit `HTTPS=1` (selbstsigniertes Zertifikat wird in `<Datenordner>/tls/` erzeugt, Fingerprint im Log) oder eigenes Zertifikat mit `TLS_CERT=/data/cert.pem` und `TLS_KEY=/data/key.pem`. Windows: beim *Web-Zugang im Netzwerk* Häkchen *HTTPS*. Bei Docker auf Unraid ist der Port dann `https://<unraid-ip>:8090`.
* **Docker** läuft nicht als root, sondern als `PUID`/`PGID` (Standard 99/100 = Unraid *nobody/users*); der Datenordner wird beim Start passend übernommen. USB-Leseköpfe/RS485-Adapter, die per `--device` durchgereicht werden, bekommen automatisch die nötige Gruppe. Notfalls `RUN_AS_ROOT=1`.
* **Dateirechte:** Konfiguration und Puffer sind nur für den Collector lesbar (Linux 600/700). Der Windows-Dienst setzt seinen Datenordner `%ProgramData%\Datencollector` auf *nur SYSTEM und Administratoren* und startet die EXE aus `%ProgramFiles%\Datencollector` (dort können normale Benutzer sie nicht austauschen). Update des Dienstes: neue EXE herunterladen und *Als Windows-Dienst einrichten* erneut ausführen.
* **Windows-Dienstkonto:** am besten ein gMSA (`--service-user FIRMA\gmsa-collector$`) oder ein eigenes Dienstkonto mit nur den nötigen Rechten. LocalSystem meldet sich bei MSSQL mit Windows-Anmeldung als Computerkonto an – nur für Tests. Das Passwort eines Dienstkontos nicht mit `--service-password` auf der Kommandozeile angeben (landet im Verlauf); ohne den Parameter wird es abgefragt.
* **Raspberry Pi:** systemd-Dienst unter eigenem Benutzer mit Härtung (`ProtectSystem=strict`, `NoNewPrivileges` …), `/etc/default/datacollector` nur für root und den Dienst lesbar. Das Installationsskript lädt den aktuellen Stand von GitHub; wer eine feste Version will, setzt `BRANCH=<tag>`.
* **TLS-Prüfung:** HTTP-Quellen prüfen Zertifikate standardmäßig; S7CommPlus merkt sich das SPS-Zertifikat; PostgreSQL, TimescaleDB, SQL Server und MariaDB/MySQL prüfen mit `verify-full` (+ CA-Datei) Zertifikat und Servername; ohne diese Prüfung könnte sich ein Rechner im Netz als Server ausgeben und bei SQL Server und MariaDB/MySQL das Passwort abfangen; OPC UA merkt sich bei Verschlüsselung das Server-Zertifikat; MQTT und LDAP mit eigener CA. Zertifikatsdateien müssen im Datenordner liegen.
* Abhängigkeiten werden wöchentlich von Dependabot geprüft; GitHub Actions sind auf feste Versionen (Commit-SHA) gepinnt.
* Sicherheitslücken bitte als GitHub-Issue (ohne Details) oder direkt an den Betreiber melden.

## Bibliotheken

Alle verwendeten Bibliotheken mit Lizenz stehen in [THIRD_PARTY.md](THIRD_PARTY.md), die Versionen in `requirements.txt`. Wichtig zu wissen:
* [s7commplus](https://pypi.org/project/s7commplus/) 0.10.0 (S7CommPlus V1/V2-TLS/V3, symbolischer Zugriff): Laut Autor funktioniert die Anmeldung mit Passwort an jeder S7-1200 G2, und eine S7-1200 mit Firmware V4.0 lässt sich verbinden. Der Datencollector selbst ist an einer S7-1214C G2 getestet.
* [influxdb-client](https://pypi.org/project/influxdb-client/) spricht InfluxDB 2.x; InfluxDB 1.8 geht über deren Kompatibilitäts-API.

## Lizenz

MIT-Lizenz, siehe [LICENSE](LICENSE). Lizenzen der verwendeten Bibliotheken: [THIRD_PARTY.md](THIRD_PARTY.md).
