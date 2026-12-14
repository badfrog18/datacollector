# Changelog

Alle nennenswerten Änderungen am Datencollector. Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), Versionierung nach [Semantic Versioning](https://semver.org/lang/de/).

## [Unreleased]

### Hinzugefügt
- Weboberfläche zeigt das Datencollector-Symbol als Favicon im Browser-Tab (auch auf Anmelde- und Einrichtungsseite) und als Home-Bildschirm-Symbol auf iOS/Android.

### Neu
- **Zusätzliches Sicherungsziel** (Reiter „Sicherung“, nur Admin): kopiert die Konfig-Sicherungen nach jeder Sicherung zusätzlich auf eine **SMB-Freigabe** (Windows, NAS; optional SMB-3-Verschlüsselung erzwingen), einen **S3-kompatiblen Speicher** (AWS, MinIO, Backblaze B2, Wasabi …) oder **WebDAV** (Nextcloud, ownCloud, NAS). Abgleich statt Einzelkopie: was am Ziel fehlt, wird nachgeholt (auch nach dem Start und nach Ausfällen); hochgeladene Sicherungen werden nicht übertragen. Am Ziel bleiben die letzten N automatischen Sicherungen (Standard 30), manuelle bleiben, bis man sie dort löscht.
- Optionale **Verschlüsselung** vor dem Hochladen als AES-256-Zip (`*.db.zip`, mit 7-Zip zu öffnen), standardmäßig an. Passphrase mindestens 12 Zeichen, aus der Oberfläche oder der Umgebungsvariable `BACKUP_PASSPHRASE` (hat Vorrang); sie wird nie protokolliert und nie an die Oberfläche zurückgegeben. Verschlüsselte Sicherungen lassen sich über „Sicherung hochladen“ wieder einspielen (Passphrase wird abgefragt, leer = gespeicherte).
- Knöpfe „Ziel testen“ (Ordner anlegen, Testdatei schreiben, auflisten, löschen, mit den Werten aus dem Formular) und „Jetzt übertragen“. Zeitüberschreitung 10 s Verbindungsaufbau / 30 s je Anfrage, Wiederholung nach 1, 5 und 15 min, dann stündlich. Fehler erscheinen in der Überwachung und werden über die Benachrichtigungskanäle gemeldet; Passwörter, Schlüssel und Passphrase werden aus Fehlermeldungen entfernt. Gespeicherte Passwörter bleiben maskiert und werden bei geänderter Adresse nicht wiederverwendet.
- API: `GET/PUT /api/backups/remote`, `POST /api/backups/remote/test`, `POST /api/backups/remote/sync`; `POST /api/backups/upload` nimmt auch `.db.zip` an (Passphrase optional im Header `X-Backup-Passphrase`). Nur Admin. Tests in tests/test_remote_backup.py (WebDAV-Test mit wsgidav, falls installiert).
- Neue Abhängigkeiten: `smbprotocol` (MIT) und `minio` (Apache-2.0), siehe THIRD_PARTY.md. WebDAV nutzt das vorhandene `requests`.
- **Health-Endpunkt und Prometheus-Metriken** für Docker/Unraid, Uptime Kuma, Prometheus/Grafana Agent. `GET /health` liefert den Gesamtzustand `ok`, `degraded` oder `fail` (HTTP 503 bei `fail`) und bleibt ohne Anmeldung erreichbar. Bewertung: laufende Verbindung mit Verbindungs-/Lesefehler bzw. aktive Datenbank mit Schreibfehler = `fail` für diesen Teil; Variablen mit Fehler, Puffer ab 80 % oder weniger als 200 MB frei = `degraded`; gesamt `fail`, wenn alle aktiven Datenbanken oder alle laufenden Verbindungen ausgefallen sind. Gestoppte Verbindungen und deaktivierte Datenbanken zählen nicht.
- `GET /health?details=1` (Zustand je Verbindung und Datenbank) und `GET /metrics` (Prometheus-Textformat: Zustand, Lesedauer letzte/Ø/max, Zyklen, Neuverbindungen, Variablen mit Fehler, geschrieben/verworfen, Puffer, Schreib- und Eingangsrate, letztes Schreiben, Laufzeit, freier Speicher). Zugriff nur mit Token (`Authorization: Bearer …`), für angemeldete Admins/Bearbeiter oder, wenn eingestellt, offen. Antworten enthalten nur Namen, Typ und Zustand, keine Adressen, Fehlertexte oder Zugangsdaten. Falsche Tokens sperren die IP nach 5 Versuchen für 5 min.
- Einstellung im Reiter „Diagnose“ (nur Admin): Zugriff „Nur mit Token“ (Standard) oder „Offen“, Token erzeugen (wird nur einmal angezeigt, gespeichert wird nur der Hash) und löschen, Beispiele für Prometheus und Uptime Kuma. Alternativ Token per Umgebungsvariable `MONITORING_TOKEN`. API: `GET/PUT /api/monitoring`, `POST/DELETE /api/monitoring/token` (nur Admin). Tests in tests/test_health.py.

### Geändert
- Docker-`HEALTHCHECK` bleibt ein Lebenszeichen: Der Container gilt als gesund, solange die Weboberfläche antwortet, auch bei `fail` (ein Neustart hilft z. B. bei nicht erreichbarer Datenbank nicht). Mit `HEALTHCHECK_STRICT=1` wird `fail` als ungesund gemeldet. `/health` liefert zusätzlich zum bisherigen `ok` das Feld `status`; `ok` ist jetzt `false` bei `fail`.
- CI: Die Beschreibung des GitHub-Releases kommt jetzt aus `.github/release-notes/v<Version>.md` (falls vorhanden) bzw. aus dem Abschnitt der Version in `CHANGELOG.md` (`tools/release_notes.py`). Bisher setzte jeder Push auf main sie auf den reinen Download-Hinweis zurück. Notes für 0.23.0 nachgetragen.

## [0.23.0] – 2026-12-14

Keine inkompatiblen Änderungen (kein BREAKING). Update wie gewohnt; die Konfiguration wird beim Start automatisch übernommen.

### Neu
- **Verbindung testen** (ersetzt „Test lesen“): prüft aus dem Container bzw. Dienst heraus in Stufen *Adresse auflösen (DNS) → Ping → Port (TCP) bzw. serielle Schnittstelle → Protokoll-Verbindung → Testwert* und erklärt Fehler je Stufe, z. B. „No route to host“ (Gerät/VLAN/Firewall/Docker-Netz), „Connection refused“ (Port zu/Dienst aus), Zeitüberschreitung, DNS. Zeigt auch die eigene Absender-IP. Nutzt die Werte aus dem Formular, auch ungespeichert; im Dialog „Neue Verbindung“ schon vor dem Speichern. UDP-Geräte (SNMP, KEBA, KNX-Tunneling) überspringen den Port-Test. Ping geht ohne Root (unprivilegiertes ICMP) oder wird übersprungen.
- **Diagnose-Seite** (neuer Reiter): je Verbindung Status, Lesedauer (letzte/Ø/max der letzten 60), Zyklen, verbunden seit, Neuverbindungen, Variablen mit Fehler und Test-Knopf; je Datenbank Schreib- und Eingangsrate (Datensätze/min, Mittel 5 min), Puffer-Füllstand, verworfene Datensätze; Verlauf der letzten Fehler; letzte Warnungen aus dem Protokoll; Systeminfo (Version, Laufzeit, freier Speicher). Aktualisiert sich alle 5 s.
- API: `POST /api/connections/{id}/diagnose` (optional `{"params": …}`), `POST /api/connections/diagnose` (`{"type", "params"}`), `GET /api/diagnostics`. Nur Admin und Bearbeiter. `POST /api/connections/{id}/test` bleibt unverändert.
- Plugins können `endpoint()` bzw. `transport`/`default_port` angeben, damit der Test weiß, wohin die Verbindung geht (Standard: Felder `host`/`port`/`url`).
- **Grenzwert-Alarme** (Reiter „Benachrichtigung“): Regeln je Variable mit *über*, *unter*, *gleich*, *ungleich* (Zahl oder Text) und *kein neuer Wert seit X min*. Mit Hysterese (Alarm geht erst, wenn der Wert den Grenzwert um diesen Betrag wieder verlassen hat), Verzögerung (Bedingung muss X min ununterbrochen anstehen) und optionalem Zeitfenster (HH:MM–HH:MM, auch über Mitternacht, z. B. „PV unter 50 W zwischen 10:00 und 16:00“). Meldung über die vorhandenen Kanäle beim Kommen und, mit „Entwarnung“, beim Gehen; dazwischen nur Erinnerungen im eingestellten Abstand. Offene Alarme überstehen einen Neustart ohne Doppelmeldung. Gestoppte Verbindungen lösen keinen Grenzwert-Alarm aus (dafür gibt es die Verbindungsüberwachung). Höchstens 200 Regeln. Zustand je Regel in der Tabelle.
- API: `POST /api/notify/alarms`, `DELETE /api/notify/alarms/{id}`; Regeln und Zustand in `GET /api/notify` (`alarms`, `alarm_state`). Nur Admin. Export/Import enthält die Regeln (Variablen über Verbindungs- und Variablennamen zugeordnet).
- Modbus-Gerätevorlagen für Wechselrichter: Huawei SUN2000, Kostal Plenticore, Victron GX, Sungrow SH-Hybrid, SolaX X1/X3 Hybrid G3/G4, GoodWe ET/EH/BT/BH, Growatt (Protokoll V1.24). Register nach Herstellerdoku, Teststand 📄.
- Modbus-Gerätevorlagen für Wärmepumpen: Lambda EU-L, iDM Navigator 2.0, Stiebel Eltron WPM über ISG, Nibe S-Serie. Register nach Herstellerdoku, Teststand 📄.
- Übersetzungen der neuen Vorlagen in allen Sprachen; Muster wie „Spannung {0} [V]“ übersetzen auch die Beschriftungen älterer Vorlagen.
- Tests für alle Modbus-Vorlagen (tests/test_modbus_templates.py).
- Grafana-Dashboards zum Importieren unter `grafana/` für InfluxDB 2.x (Flux), PostgreSQL, MariaDB/MySQL und MSSQL, jeweils Deutsch und Englisch: letzter Wert, Verlauf, Verbrauch je Tag aus Zählerständen (Tagesgrenze in Ortszeit), letzte Werte inkl. Text und geschriebene Werte je Verbindung. Erzeugt mit `tools/gen_grafana.py`, geprüft durch `tests/test_grafana.py`. SQL nur für das Tabellenformat „Zeilen“.
- **Formel-Variablen** (neuer Verbindungstyp „Berechnet (Formel)“): rechnet aus den aktuellen Werten anderer Verbindungen, z. B. `max(0, [Fronius/PAC] - [Zähler/Einspeisung])` für den Eigenverbrauch. Eigener Parser ohne `eval`: `+ - * / % ^`, Klammern, Vergleiche (1/0), `min max avg abs round sqrt floor ceil`, `if(b, x, y)` und `default(x, ersatz)`. Variablen als Name oder `[Verbindung/Variable]` (nötig, wenn der Name in mehreren Verbindungen vorkommt). Eingangswerte sind die angezeigten Werte nach Faktor/Offset und Zähler-Bereinigung. Fehlt ein Wert, ist er älter als „Max. Alter der Eingangswerte“ (Standard 120 s, 0 = unbegrenzt), keine Zahl oder wird durch 0 geteilt, wird nichts geschrieben und der Grund steht beim Wert. Formeln derselben Verbindung dürfen aufeinander aufbauen (Reihenfolge egal, Zirkelbezüge werden erkannt). Ergebnisse laufen wie normale Variablen durch Faktor/Offset, Schreibmodus, Zähler, Alarme und Ziele. Syntax wird beim Speichern geprüft (auch Mehrfachänderung und CSV-Import). Tests: tests/test_formula.py.
- Plugins können `validate_variable(params)` angeben, um Variablen-Parameter beim Speichern zu prüfen.
- **Automatische Konfig-Sicherung** (Reiter „Sicherung“, nur Admin): täglich zur eingestellten Stunde (Standard 3 Uhr) eine vollständige, konsistente Kopie der `collector.db` nach `<Datenordner>/backups` bzw. `BACKUP_DIR` (z. B. andere Unraid-Freigabe). Enthält auch Passwörter/Tokens, damit nach dem Wiederherstellen nichts neu einzugeben ist; angemeldete Sitzungen werden entfernt, Dateien nur für den eigenen Benutzer lesbar (0600/0700). Aufbewahrt werden die letzten N automatischen Sicherungen (Standard 14); manuelle, hochgeladene und die Sicherung vor einer Wiederherstellung bleiben, bis man sie löscht. Liste mit „Jetzt sichern“, Herunterladen, Hochladen, Wiederherstellen und Löschen. Beim Wiederherstellen wird vorher der aktuelle Stand gesichert, die Datei geprüft (SQLite, Integrität, Tabellen, nicht von neuerer Version), danach starten alle Verbindungen neu und alle Benutzer müssen sich neu anmelden; Änderungsprotokoll und Zählerstände bleiben aktuell. Fehlgeschlagene automatische Sicherung meldet die Benachrichtigung. Herunterladen steht im Änderungsprotokoll.
- API: `GET/POST /api/backups`, `PUT /api/backups/settings`, `POST /api/backups/upload`, `GET/DELETE /api/backups/{name}`, `POST /api/backups/{name}/restore`. Nur Admin. Tests in tests/test_backup.py.

### Geändert
- Unraid-Vorlage und CA-Profil: Beschreibung nennt jetzt die mehrsprachige Weboberfläche (8 Sprachen) statt „web UI (German)“.
- Docker-Image basiert jetzt auf Python 3.13 (vorher 3.12); alle Abhängigkeiten haben Wheels für amd64 und arm64. Windows-EXE bleibt vorerst auf 3.12 (#1).
- paho-mqtt 2.2 (Fehlerbehebungen bei Keepalive, QoS-2-Zählung und fehlerhaften Paketen) (#8).
- CI: GitHub Actions auf aktuelle Major-Versionen (Node 24) angehoben, weiter auf Commit-SHAs gepinnt: checkout 7.0.1, setup-python 7.1.0, setup-qemu 4.4.0, setup-buildx 4.4.1, login 4.8.0, metadata 6.2.0 (#2–#7).
- Unraid-Vorlage: neue Felder *Backup folder* (`/backups`) und `BACKUP_DIR` für die Konfig-Sicherung auf einer eigenen Freigabe (Standard weiter im appdata-Ordner).
- Modbus TCP: Beschreibung nennt alle Arten von Gerätevorlagen.
- Wiki: neue Seiten *Berechnet (Formel)*, *Verbindungstest und Diagnose*, *Konfig-Sicherung*, *Grafana-Dashboards*; Grenzwert-Alarme, neue Modbus-Vorlagen, `BACKUP_DIR`, Plugin-Hooks und Sicherheitshinweise ergänzt. README (EN/DE) auf den neuen Stand gebracht.
- Unraid-Vorlage und CA-Profil verweisen für Support jetzt auf den Forum-Thread https://forums.unraid.net/topic/201595-support-badfrog18-datencollector/ (vorher GitHub-Issues).

### Sicherheit
- Konfig-Sicherung: hochgeladene Dateien mit Triggern oder Views werden abgelehnt. Sie wären beim Wiederherstellen in die laufende Datenbank übernommen worden und dort bei Zugriffen mitgelaufen (nur Admins können hochladen; Schwere mittel).

### Behoben
- Docker: ein mit `BACKUP_DIR` gesetzter eigener Sicherungsordner wurde von Docker als root angelegt, die Sicherung scheiterte dann an fehlenden Rechten. Der Container übernimmt den Ordner jetzt beim Start für `PUID`/`PGID`.
- Übersetzung „Unit-ID / Slave-ID“ fehlte in sechs Sprachen.
- Benachrichtigungen: mehrzeilige Störungs- und Entwarnungsmeldungen wurden nicht übersetzt (nur einzelne Zeilen), wenn als Sprache nicht Deutsch eingestellt war.
- Passwörter/Tokens in Fehlermeldungen (z. B. Tasmota-URL mit `?password=…`) werden im Verbindungsstatus, in der Diagnose und im Testergebnis durch `***` ersetzt.
- JSON-Pfad: Schlüssel mit Punkten (z. B. OBIS-Kennzahlen `1.8.0` vom AMIS-Leser) werden jetzt gelesen, statt mit `KeyError '1'` zu scheitern. Betrifft MQTT und alle HTTP/JSON-Quellen. Danke an @ChristianAT (#10).

## [0.22.0] – 2026-12-12
- Ältere Versionen: siehe Commit-Historie bzw. GitHub-Releases.
