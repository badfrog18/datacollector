# Changelog

Alle nennenswerten Änderungen am Datencollector. Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), Versionierung nach [Semantic Versioning](https://semver.org/lang/de/).

## [Unreleased]

### Neu
- **Lizenztexte aller Bibliotheken liegen bei**, wie es MIT, BSD, Apache und LGPL bei der Weitergabe verlangen: in der Weboberfläche im Info-Fenster unter „Lizenzen der Bibliotheken“ (offline), in der Android-App unter Einstellungen und beim Release neben der Windows-EXE als `Datencollector-Lizenzen.txt`. Der Windows-EXE fehlten sie bisher. Die Texte werden beim Bauen aus den tatsächlich enthaltenen Paketen gesammelt und stimmen damit auch nach Updates.
  - REST-API: `GET /api/licenses` liefert sie als Text, nur mit Anmeldung (Admin, Bearbeiter). `/api/v1` und MCP sind unverändert.
- **MCP: Alarm- und Anomalie-Regeln anlegen und ändern**, z. B. „melde dich, wenn die Wärmepumpe zu oft taktet“. Neue Werkzeuge `save_alarm`, `save_anomaly` und `learn_anomaly` (Profil aus der Datenbank anlernen) sowie `get_anomalies` (Regeln mit Status, Lernstand, letztem Wert und üblichem Bereich). Es gelten dieselben Prüfungen wie in der Oberfläche, Variablen werden über Verbindung und Name angegeben, beim Ändern bleiben nicht angegebene Felder unverändert. Nur für Admins wie der Reiter Benachrichtigung, zum Schreiben mit Schreib-Token, jede Änderung steht im Änderungsprotokoll. Löschen geht bewusst nicht, abschalten mit `enabled=false`.
  - `get_alarms` liefert zusätzlich die `id` der Regel. Die REST-API ist unverändert.

- **Geräte als Baum sortieren**, mit bis zu vier Ordner-Ebenen über den Verbindungen, z. B. Standort, Halle, Linie, Anlage. Der Ordner steht in den Einstellungen der Verbindung (mit Vorschlägen aus den vorhandenen), lässt sich für mehrere gemeinsam setzen oder mit der Maus ziehen. Ganze Ordner lassen sich umbenennen, verschieben und auf- und zuklappen. Am Ordner stehen Anzahl, Fehler und Warnungen der Geräte darin. Dazu eine Suche nach Gerät, Typ oder Ordner. Der Reiter Verlauf und die Diagnose zeigen denselben Baum.
  - Die Variablenauswahl bei Alarmen, Anomalien und Dashboard-Kacheln öffnet ein Fenster mit Baum und Suche, sobald es Ordner oder mehr als 10 Verbindungen gibt. In Berichten sind die Variablen ebenfalls nach Ordnern gegliedert, die Suche findet auch Gerät und Ordner.
  - Nur Sortierung: Messwerte, Tabellen, Tags und Namen bleiben, und laufende Verbindungen lesen beim Umsortieren ohne Unterbrechung weiter. Ohne Ordner bleibt die Liste flach wie bisher. Export, Import und Sicherung nehmen die Ordner mit.
  - REST-API: Feld `folder` (Liste von oben nach unten, z. B. `["Werk 1", "Halle 2"]`) bei `/api/connections` (ohne Angabe unverändert), im Sammelaufruf, in `/api/v1/connections`, `/api/history/series` und `/api/diagnostics`; neu `POST /api/connections/move-folder`. MCP: `folder` bei `create_connection`, `update_connection`, `get_connection`, `get_diagnostics` und `list_connections`, dessen Suche auch Ordner findet.

### Geändert
- „Aus Datenbank anlernen“ zählt jetzt bei der Grenze für gleichzeitige Datenbank-Abfragen mit (3 je Benutzer, 8 insgesamt).
- `THIRD_PARTY.md` nennt jetzt auch alle Unterpakete und die fertig übersetzten Teile (FreeTDS, OpenSSL, libpq und weitere). Ein Test prüft Liste und Texte bei neuen Abhängigkeiten.

## [0.34.0] – 2027-01-02

Ausfälle von Geräten und Datenbanken sind jetzt sichtbar, S7-Verbindungen verbinden nach einem Ausfall wieder selbst. Keine inkompatiblen Änderungen.

### Neu
- **Verbindungsstatus je Verbindung aufzeichnen.** Option in den Einstellungen der Verbindung (auch für mehrere gemeinsam), Standard aus. Schreibt eine eigene Variable `Verbindungsstatus` in dieselben Datenbanken: 1 = gelesen, 0 = Lesen nicht möglich, auch während der Collector auf das Neuverbinden wartet. Im Verlauf lässt sich damit eine echte Leselücke von einem Datenbankausfall unterscheiden. Fehlt auch der Status, lief die Verbindung oder der Collector nicht.
  - Der Status wird immer geschrieben, unabhängig von „nur bei Änderung“ und „Aufzeichnen nur wenn“, und geht durch denselben Puffer. Tabellen und Messwerte bleiben, wie sie sind. Die Variable lässt sich umbenennen und in Alarmen, Kacheln, Formeln und Grafana verwenden.
  - Liefert nur ein Teil der Variablen keinen Wert (z. B. falsche Adresse), bleibt der Status 1. Ausschalten deaktiviert die Variable nur, damit Alarme und Kacheln erhalten bleiben.
  - REST-API: Feld `record_status` bei `/api/connections` (ohne Angabe unverändert) und in `/api/v1/connections`, `connection_status` in `/api/v1/variables`. MCP: `record_status` bei `create_connection` und `update_connection`. Export und Import der Konfiguration nehmen die Option mit, Gerätevorlagen und CSV nicht.
- **Hängende Verbindungen werden nach Sekunden gemeldet**, in der Oberfläche, der Diagnose und im Log. Keine Antwort beim Lesen: nach 5 s, bei langsamen Geräten nach dem Dreifachen der üblichen Dauer (erster Lesevorgang 30 s, Laden der S7-Symboltabelle 60 s). Keine Antwort der Datenbank: nach 10 s, bei langsamen nach dem Fünffachen. Bisher fiel ein Hänger gar nicht auf, wenn die Antwort am Ende doch noch kam.

### Geändert
- **Verlauf zeigt Lücken automatisch nach dem Takt der Variable** (neue Vorgabe): Die Linie wird unterbrochen, wenn drei Abfragen fehlen, frühestens nach 5 s. Bisher wurde ohne Auswahl immer verbunden und frühestens ab 15 min eine Lücke gezeigt. Dazu neu „Lücke ab 1 min“. Eine selbst gewählte Einstellung bleibt. Variablen ohne festen Takt (nur bei Änderung ohne Pflichtwert, mit Bedingung, nur neue MQTT-Nachrichten oder KNX-Telegramme) bleiben verbunden. Bei langen Zeiträumen ist eine Lücke erst ab zwei Rasterschritten sichtbar, dann hineinzoomen.
- Auch „Lücke ab 15 min / 1 h / 6 h“ richtet sich nach dem Takt: Seltener abgefragte Variablen und verdichtete alte Werte zeigen keine falschen Lücken mehr.

### Behoben
- **S7CommPlus und S7 PUT/GET verbinden nach einem Ausfall der SPS wieder neu** (hoch). Schloss die SPS die Verbindung oder antwortete sie nicht mehr (Neustart, Netzwerk kurz weg), blieben alle Variablen mit „Not connected“ stehen, bis die Verbindung von Hand neu gestartet wurde. Solange wurde nichts aufgezeichnet. Jetzt erkennt der Collector den Abbruch und verbindet selbst neu. REST-API und MCP sind unverändert.

## [0.33.0] – 2026-12-30

Sicherheitsrelease mit inkompatiblen Änderungen, siehe BREAKING. Bitte vor dem Update lesen.

### BREAKING
- **PostgreSQL und TimescaleDB: kein Klartext-Passwort ohne geprüftes Zertifikat.** Verlangt der Server das Passwort im Klartext, verbindet der Collector nur noch mit SSL `verify-ca` oder `verify-full`, als Datenbank und als Quelle. Sonst könnte sich ein Rechner im Netz als Datenbank ausgeben und das Passwort abfragen.
  - **Betroffen** sind nur Server, die in `pg_hba.conf` für den Collector `password`, `ldap`, `pam` oder `radius` eintragen, bei SSL `disable`, `prefer` oder `require`. `scram-sha-256` (Standard seit PostgreSQL 14) und `md5` laufen unverändert weiter, auch ohne TLS.
  - **Umstellen:** Zertifikat der CA (oder das selbstsignierte des Servers) als PEM in den Datenordner legen, unter *CA-Zertifikat (Datei)* eintragen und SSL auf `verify-ca` oder `verify-full` stellen. Oder am Server `password` durch `scram-sha-256` ersetzen und das Passwort des Benutzers neu setzen. Bis dahin puffert der Collector die Werte, die Fehlermeldung nennt beide Wege.
  - REST-API und MCP sind unverändert.
- **MariaDB/MySQL: Anmeldearten, die das Passwort selbst übertragen, nur mit geprüftem Zertifikat**, als Datenbank und als Quelle.
  - **Betroffen** sind nur Benutzer, die am Server mit `sha256_password`, `mysql_clear_password` oder PAM (`dialog`) angelegt sind, z. B. bei Anmeldung über LDAP. `mysql_native_password`, `caching_sha2_password` (Standard seit MySQL 8) und `ed25519` laufen unverändert weiter.
  - **Umstellen:** Bei der Verbindung bzw. Datenbank SSL auf `verify-full` stellen und das Zertifikat der CA eintragen. Oder am Server einen Benutzer mit üblicher Anmeldeart anlegen. Die Fehlermeldung nennt beide Wege.
  - **Grenze:** Mit `caching_sha2_password` kann ein Rechner, der sich im Netz als Datenbank ausgibt, das Passwort weiterhin abfragen, wenn SSL auf `prefer` oder `require` steht. Davor schützt nur `verify-full`.
- **OPC UA mit Verschlüsselung: Das Zertifikat des Servers muss gleich bleiben.** Es wird beim ersten Verbinden gemerkt (wie bei S7CommPlus). Zeigt der Server danach ein anderes, verbindet der Collector nicht und nennt den neuen Fingerprint.
  - **Umstellen:** Beim Update ist nichts zu tun. Nach einem gewollten Zertifikatswechsel den neuen Fingerprint in das neue Feld *Zertifikat-Fingerprint* eintragen. Policy `None` ist nicht betroffen.
- **Grenzen in REST-API und MCP**, die bisher fehlten. Übliche Aufrufe bleiben darunter:
  - Zeitlimit von Verbindungen höchstens 60 s (SQL-Quellen 300 s, D0/SML 120 s). Größere gespeicherte Werte gelten weiter als Eintrag, wirken aber nur bis zur Grenze.
  - Anfragen an die Oberfläche und API höchstens 16 MB, von Betrachtern 1 MB (sonst 413). Höchstens 20.000 Variablen und 10.000 Verbindungen je Sammelaufruf (sonst 422), 1.000 gespeicherte Ansichten.
  - Tests und Suchen: 8 gleichzeitig, 16 warten, danach 429. Bitte kurz später wiederholen.
  - Tabellen und Spalten einer SQL-Quelle durchsuchen darf nur noch ein Admin (sonst 403), wie schon beim Anlegen solcher Quellen.
  - SNMP nimmt OIDs nur noch als Zahlen an (`1.3.6.1.2.1.1.3.0`). Namen wie `sysUpTime.0` bitte durch die Zahlen ersetzen.
  - Eigene HTTP-Header `X-Forwarded-For`, `X-Forwarded-Proto` und `Forwarded` sind in Verbindungen nicht mehr erlaubt. Bitte aus dem Feld entfernen, sonst meldet die Verbindung einen Fehler.
  - CSV-Export der Variablen: Vor Texten, die ein Tabellenprogramm als Formel ausführen würde, steht ein Hochkomma. Der Import entfernt es wieder; eigene Skripte müssen das beachten.

### Sicherheit
- **Modbus RTU und SML/D0, Dateien überschreiben (hoch):** Das Feld *Schnittstelle* nimmt nur noch Gerätenamen an (`/dev/...`, `COM3`). Bisher waren auch Adressen der seriellen Bibliothek möglich; mit `spy://...?file=<Pfad>` konnte ein Bearbeiter oder ein Schreib-Token beliebige Dateien des Dienstes leeren, z. B. `collector.db`. Der Verbindungstest verrät auch nicht mehr, ob ein beliebiger Pfad auf dem Server existiert. Wer dort `socket://` oder `rfc2217://` eingetragen hatte, stellt *Anschluss* auf TCP bzw. Gateway um (RFC 2217 wird nicht mehr unterstützt, im Gerät auf reines TCP umstellen).

Befunde aus dem Gesamtscan vom 30.12.2026 über das ganze Repository. Am Code geprüft, nur echte behoben. Der hohe Befund steht oben. REST-API und MCP behalten Aufrufe und Formate, die Korrekturen gelten dort mit; neue Grenzen stehen unter BREAKING.

Mittel:
- **SQL Server und MariaDB/MySQL: TLS einstellbar.** Neue Felder *SSL* und *CA-Zertifikat (Datei)*, für Datenbanken und Quellen. `prefer` (Vorgabe) verhält sich wie bisher, `require` verschlüsselt immer, `verify-full` prüft zusätzlich Zertifikat und Servernamen. Wichtig bei SQL Server: Ohne `require` ist oft nur die Anmeldung verschlüsselt, nicht die Daten. Vor einem Angreifer, der sich im Netz als Server ausgibt, schützt nur `verify-full`. REST-API und MCP: Parameter `sslmode` und `ssl_ca`.
- **JSON über HTTP:** Eine Adresse mit Backslash konnte Zugangsdaten an einen fremden Server schicken.
- **Größe von Anfragen:** Die Grenze ließ sich ohne Längenangabe umgehen, ein Lese-Token konnte so den Speicher füllen.
- **Tasmota:** Das Passwort stand im Fehlertext des Verbindungstests und im Log.
- **Lange Laufzeiten durch präparierte Texte:** SVG-Bilder, BACnet-Objekte und die Übersetzung von Gerätetexten werden ohne aufwendige Suchmuster ausgewertet.
- **Zeitlimits ohne Obergrenze** konnten alle Threads belegen und die Oberfläche anhalten. Tests und Suchen laufen jetzt in einem eigenen, begrenzten Bereich.
- **Riesige Zahlen von Geräten** (z. B. `1` mit 400 Nullen, SML-Zehnerpotenzen) hielten Lesen und Alarme an. Sie werden verworfen und gemeldet.
- **Antworten und Feldnamen von Geräten sind begrenzt** (32 MB je Antwort, 5.000 Felder je Variable).
- **Berichte und Vorschau der Aufbewahrung** zählen zum Limit gleichzeitiger Abfragen, beim Abruf mit 60 s Gesamtfrist. Zeitgesteuerte Berichte dürfen länger rechnen.

Niedrig:
- **Anmeldung:** Die Sperre lässt sich nicht mehr durch gleichzeitige Versuche umgehen. Antwort und Dauer verraten nicht mehr, ob es einen Benutzer gibt oder ob er deaktiviert ist. Der Notfall-Admin (`WEBUI_USER`) ist von der Sperre je Benutzername ausgenommen, damit niemand ihn aussperren kann; die Sperre je Adresse gilt auch für ihn. Nach der Anmeldung führt kein Link mehr auf fremde Seiten.
- **Notfall-Admin:** Ein geändertes `WEBUI_PASSWORD` ersetzt das alte beim nächsten Start, ein entferntes macht es ungültig. Ein in der Oberfläche selbst gesetztes Passwort bleibt, ebenso das alte, solange es keinen anderen Admin gibt (Warnung im Log). Wer `WEBUI_PASSWORD` schon vor diesem Update geändert hat, setzt das Passwort dieses Benutzers einmal unter *Benutzer* neu; sonst gilt das frühere weiter.
- **Domäne:** Bekommt eine neue Person einen früher vergebenen Kontonamen, übernimmt sie keine API-Tokens und Sitzungen. Gesperrte und abgelaufene Konten werden auch in OpenLDAP, 389 DS und FreeIPA erkannt.
- **API-Tokens:** Falsche Tokens sperren nicht mehr alle Zugriffe hinter demselben Proxy.
- **Änderungsprotokoll:** Fehlgeschlagene Anmeldungen können andere Einträge nicht mehr verdrängen.
- **Betrachter** sehen bei fehlgeschlagenen Datenbank-Abfragen nur noch eine allgemeine Meldung.
- **Zugangsdaten in Adressen und im Body** einer HTTP-Verbindung und ihrer Variablen (z. B. `?token=` im Pfad) werden angezeigt und exportiert wie Passwörter: maskiert. Ändert man das Feld, sind sie neu einzugeben. Bekommt die Verbindung eine andere Adresse, muss man sie vorher aus den Variablen entfernen. REST-API: `/api/connections`, `variables.csv` und MCP `list_variables` zeigen dort `********`; unverändert zurückgeschickt bleibt der gespeicherte Wert.
- **PostgreSQL und TimescaleDB:** Antwortet der Server nicht mehr, trennt der Collector nach einer Frist, statt endlos zu warten.
- **InfluxDB:** Namen mit Backslash am Ende hielten den Puffer an. Ist eine Anfrage dem Server zu groß, wird sie geteilt; nur der einzelne zu große Datensatz entfällt.
- **ETS-Import, MQTT, OPC UA, IP-Symcon, WebDAV, Übernahme alter Werte und Gerätevorlagen** haben Grenzen für Menge, Tiefe und Zeit. Der ETS-Import braucht deutlich weniger Speicher.
- **Grafana-Dashboards:** Werte aus der Adresszeile werden in Abfragen maskiert. Vorhandene Dashboards bitte neu importieren.
- **KEBA:** Der UDP-Port wird allein belegt, ein zweites Programm auf demselben Rechner kann nicht mehr mitlesen.
- **Benachrichtigungen** gehen als reiner Text hinaus, Gerätetexte werden nicht als HTML gedeutet.
- **Docker:** Rechte und Besitzer des Sicherungsordners werden beim Start nur geändert, wenn er leer ist oder nur Sicherungen des Collectors enthält.
- **Windows-Dienst:** Der Datenordner wird abgesichert, bevor Zugangsdaten hineinkommen. Gehört er vor der ersten Installation einem anderen Benutzer und enthält Dateien, bricht die Installation ab. Das Fenster öffnet den Port, mit dem der Dienst eingerichtet ist.
- **MCP:** Der Server weist KI-Programme darauf hin, dass Texte von Geräten Daten sind und keine Anweisungen.
- **Bau der Windows-Version:** Schreibrechte auf das Repository hat nur noch der Schritt, der das Release anlegt.

Befunde aus einem Scan vom 30.12.2026, gegen v0.32.0 nachgeprüft (kein kritischer oder hoher, 3 × mittel, 3 × niedrig behoben). REST-API und MCP behalten ihre Aufrufe und Formate; die Korrekturen gelten dort mit.
- **Gespeicherte Passwörter beim Wechsel des Typs (mittel):** Wer den Typ einer Verbindung oder Datenbank ändert, muss das Passwort neu eingeben. Bisher konnte ein Bearbeiter z. B. MQTT auf Modbus TCP umstellen und bekam das gespeicherte Passwort im Klartext angezeigt. Passwörter, die von einem früheren Typ übrig sind, werden jetzt ebenfalls maskiert.
- **Einzelne ungültige Textzeichen blockierten die Datenbank (mittel):** Ein halbes Unicode-Zeichen (`"\ud800"`, z. B. per MQTT) hielt InfluxDB 2.x und die interne Datenbank dauerhaft an, auch für alle anderen Verbindungen. Es wird jetzt durch `�` ersetzt, wie schon bei den übrigen Datenbanken.
- **S7CommPlus, Passwort erst nach Prüfung des Zertifikats (mittel):** Das gemerkte Zertifikat der SPS wird schon beim TLS-Aufbau geprüft. Bisher meldete sich der Collector mit dem Schutzstufen-Passwort an und verglich das Zertifikat erst danach.
- **MQTT, Speicher begrenzt (niedrig):** Je Verbindung höchstens 64 MB und 50.000 Topics, danach fallen die ältesten Nachrichten weg (direkt abonnierte Topics bleiben). Nachrichten über 4 MB werden nicht ausgewertet, die Variable zeigt dann einen Fehler.
- **SQL als Quelle, Schreibschutz (niedrig):** Die Prüfung auf reine Leseabfragen ließ sich mit einem Hochkomma in einem Kommentar oder Spaltennamen täuschen. Sie zerlegt die Abfrage jetzt nach den Regeln der jeweiligen Datenbank und lehnt Unklares ab, z. B. `\'` in Texten bei MariaDB/MySQL (stattdessen `''` schreiben). Der eigentliche Schutz bleibt ein Datenbank-Benutzer nur mit Leserechten.
- **Import der Konfiguration (niedrig):** Zahlenfelder und Schreibregeln werden geprüft, bevor etwas geändert wird. Bei einem Fehler bleibt die vorhandene Konfiguration unverändert.

## [0.32.0] – 2026-12-28

Keine inkompatiblen Änderungen (kein BREAKING). Bestehende Installationen bleiben unverändert.

### Neu
- **Alte Werte übernehmen, von jeder Datenbank in jede:** Der Collector kopiert die bisherigen Werte in eine andere Datenbank, z. B. beim Umstieg von InfluxDB auf TimescaleDB oder von der internen Datenbank auf SQL Server. Quelle und Ziel können InfluxDB 2.x, InfluxDB 3.x, TimescaleDB, PostgreSQL, MariaDB/MySQL, SQL Server und die interne Datenbank sein, SQL im Zeilen- und im Spaltenformat. Unter *Datenbanken* das Ziel wählen, dann *Alte Werte übernehmen → Quelle → Vorschau → Übernahme starten*. Beide Datenbanken müssen dafür angelegt sein.
  - Läuft im Hintergrund, der Collector schreibt weiter. Die Quelle wird nur gelesen. Übernommen wird alles, was der Collector geschrieben hat, auch von gelöschten oder umbenannten Variablen; fremde Daten in derselben Datenbank nicht.
  - **Keine doppelten Werte:** Schon vorhandene Werte werden ausgelassen, auch wenn beide Datenbanken parallel beschrieben werden. Nach Anhalten, Verbindungsabbruch oder Neustart geht es an derselben Stelle weiter, ein zweiter Lauf holt nur neue Werte nach. Die Quelle zählt jeden Abschnitt vorab; fehlen beim Lesen Werte, wird er wiederholt.
  - Die Einheit kommt aus der Quelle, sonst aus der heutigen Einstellung der Variable. Die Verdichtung beider Datenbanken ruht währenddessen. Bei TimescaleDB werden fertige Abschnitte gleich komprimiert.
  - **Ja/Nein-Werte:** SQL-Datenbanken speichern sie als 1/0. Beim Übernehmen nach InfluxDB werden daraus wieder Ja/Nein-Werte, sofern die Variable im Ziel schon so steht oder gerade gelesen wird. Passt ein Wert nicht zum Datentyp im Ziel, wird er ausgelassen, gezählt und der Grund angezeigt.
  - **Grenzen:** Eine gemeinsame Tabelle im Spaltenformat speichert kein Measurement und Namen nur gekürzt. Der Collector ergänzt beides aus der Konfiguration; bei gelöschten Verbindungen gelten der Verbindungs- und der Spaltenname. Reicht die Höchstgröße der internen Datenbank nicht, startet die Übernahme nicht (sie würde sonst die ältesten Werte wieder löschen).
  - Schnittstellen (nur ergänzt): `GET /api/v1/migration` und MCP `get_migration` zeigen den Stand. Starten und anhalten kann nur ein Admin (`/api/migration/start`, `/stop`).
- **Log für Fehler und Warnungen**, das Neustarts und Updates übersteht (*Diagnose → Fehler und Warnungen*). Es hält fest, welche Verbindung, Variable oder Datenbank wann welchen Fehler hatte, dazu Warnungen und Starts des Programms. Filter nach Quelle, Stufe, Text und nur noch bestehenden Fehlern.
  - Wiederholt sich ein Fehler, bleibt es ein Eintrag mit Beginn, Ende und Anzahl. Kommt er innerhalb von 10 Minuten wieder, wird der Eintrag fortgesetzt. Fällt eine ganze Verbindung aus, steht nur die Verbindung im Log, nicht jede Variable.
  - Gespeichert in `log.db` neben der `collector.db`, 90 Tage und höchstens 20.000 Einträge je Art (Verbindungen, Datenbanken, Programm), einstellbar. Nicht Teil der Sicherung. Passwörter und Tokens in Adressen werden entfernt.
  - **Export als XML oder TXT**, jeweils alle Einträge zum gewählten Filter, Zeiten in der Zeitzone des Browsers. Für Skripte auch mit API-Token: `GET /api/log/export?format=xml` (oder `txt`).
  - Ersetzt auf der Diagnose-Seite die Tabellen *Letzte Fehler* und *Letzte Warnungen im Protokoll*, die beim Neustart leer waren.
  - Schnittstellen (nur ergänzt): `GET /api/v1/log` und MCP `get_log`. `/api/diagnostics` und `get_diagnostics` sind unverändert.
- **Änderungsprotokoll exportieren:** Unter *Benutzer → Änderungsprotokoll* gibt es jetzt *XML exportieren* und *TXT exportieren*, jeweils mit allen gespeicherten Einträgen (angezeigt werden 300). Nur für Admins, für Skripte mit Admin-Token: `GET /api/audit/export?format=xml` (oder `txt`). REST-API v1 und MCP sind unverändert, sie geben das Änderungsprotokoll bewusst nicht aus.
- **Aufbewahrung der Logs einstellbar** (*Diagnose → Aufbewahrung der Logs*, nur Admin): Tage und Höchstzahl der Einträge, getrennt für Fehler und Warnungen und für das Änderungsprotokoll. Ohne Änderung gelten 90 Tage und 20.000 Einträge je Art, beim Änderungsprotokoll wie bisher die letzten 5.000 Einträge ohne zeitliche Grenze. Möglich sind bis zu 3.650 Tage (0 = unbegrenzt) und 100.000 Einträge. Für Skripte: `GET`/`PUT /api/log/settings`.

### Verbessert
- **MCP: alle Felder einer Variable einstellbar.** `update_variables` und `add_variables` kennen jetzt auch Zählerart (`meter`, beim Ändern neu) und Zähler-Optionen (`meter_options`: Überlauf, max. Verbrauch je Stunde, 0-Werte, Stichtag), Schreibregel samt Bedingung (`write`), Measurement und Tags, `add_variables` zusätzlich das Abfrageintervall. Einheiten dürfen wie in der Oberfläche 16 statt 12 Zeichen haben. `list_variables` zeigt diese Einstellungen, wenn sie vom Standard abweichen. Nur ergänzt, bisherige Aufrufe bleiben gültig. In der REST-API waren alle Felder schon vorhanden.
- **TimescaleDB:** Lädt der Datenbankserver die Erweiterung nicht („must be preloaded“, z. B. wenn der Datenordner mit einem Image ohne TimescaleDB angelegt wurde), nennt der Verbindungstest jetzt Ursache und nötigen Befehl. REST-API und MCP sind unverändert.
- **Diagnose:** In den Tabellen *Verbindungen* und *Datenbanken* stehen die Überschriften der Zahlenspalten jetzt rechtsbündig über ihren Werten. Auf breiten Bildschirmen lag z. B. die Lesedauer weit rechts neben ihrer Überschrift.
- **S7CommPlus:** Das planmäßige Neuladen der Symboltabelle (zyklisch oder per *Symbole neu laden*) gilt nicht mehr als Warnung, sondern als Info im Programmprotokoll. Bisher verdrängte es auf der Diagnose-Seite alle 15 Minuten echte Warnungen. Neuladen nach Lesefehler oder Programmänderung und fehlgeschlagenes Neuladen bleiben Warnungen. REST-API und MCP sind unverändert, `get_diagnostics` zeigt die Meldung entsprechend auch nicht mehr.

### Behoben
- **evcc: keine Warnung mehr bei fehlender Ladespannung.** Nach einem Neustart liefert evcc `loadpoints[n].chargeVoltages` je nach Wallbox erst wieder, wenn ein Auto angesteckt ist. Bis dahin zeigte die Verbindung „Variable(n) mit Fehler“ (`KeyError: 'chargeVoltages'`). Das gilt jetzt als „kein Wert“, geschrieben wird nichts. Falsche Pfade und nicht vorhandene Ladepunkte melden weiter einen Fehler. REST-API und MCP brauchen keine Anpassung: Bis zum ersten Wert fehlen diese Variablen dort in der Liste der aktuellen Werte, wie jede noch nie gelesene Variable.

### Sicherheit
Befunde der Prüfung vor v0.32.0 (kein kritischer oder hoher, 3 × mittel, 6 × niedrig), bis auf Pillow behoben. Alles außer der Basic-Auth-Meldung und Pillow betraf nur neue Funktionen dieser Version:
- **Übernahme alter Werte, SQL-Injection (mittel):** Tabellen- und Spaltennamen, die der Collector aus der Datenbank liest, werden in Abfragen maskiert. Beachtet werden nur noch Namen, wie der Collector sie selbst anlegt. Bisher hätte ein anderer Benutzer derselben Datenbank über einen präparierten Tabellennamen Abfragen mit den Rechten des Collectors ausführen können.
- **Übernahme aus InfluxDB (mittel):** Antworten haben jetzt Grenzen für Zeit und Menge. Bisher konnte eine Gegenstelle, die endlos sendet, den Speicher füllen.
- **Log (mittel):** Ein Gerät mit ständig wechselnden Fehlertexten füllt das Log nicht mehr: höchstens 5 neue Einträge je Variable, Stufe und 10 Minuten, danach zählt der letzte weiter. Nach vielen neuen Einträgen wird sofort aufgeräumt statt erst nach einer Stunde.
- **Export der Logs (niedrig):** Die Dateien werden seitenweise gelesen und laufend gesendet, statt ganz im Speicher zu entstehen. Sortiert ist der Export jetzt nach Beginn, neueste zuerst.
- **Vorschau der Übernahme (niedrig):** Es läuft nur eine gleichzeitig (sonst 409), Abfragen an PostgreSQL haben eine Zeitgrenze. Unmögliche Datenbank-Nummern ergeben 422 statt eines Serverfehlers (500).
- **Aufbewahrung der Logs (niedrig):** `PUT /api/log/settings` nimmt nur noch ganze Zahlen an (kein Text, kein `true`), und das Änderungsprotokoll nennt alte und neue Werte.
- **Basic-Auth (niedrig):** Die Warnung nach zu vielen Fehlversuchen nennt den Benutzernamen nicht mehr, er steht nur im Änderungsprotokoll (Admin).
- **Offen (niedrig):** Pillow 13.0.0 hat eine bekannte Schwachstelle (CVE-2026-137940) in einer Funktion, die der Collector nicht verwendet. Eine korrigierte Version gibt es noch nicht.
- REST-API v1 und MCP sind unverändert.

### Dokumentation
- README und Wiki (Deutsch und Englisch) um Übernahme alter Werte, Log für Fehler und Warnungen, Export und Aufbewahrung der Logs ergänzt.

## [0.31.0] – 2026-12-26

Keine inkompatiblen Änderungen (kein BREAKING). Bestehende Installationen bleiben unverändert.

### Neu
- **TimescaleDB als Datenbank:** neuer Typ „TimescaleDB (PostgreSQL)“ für PostgreSQL mit dieser Erweiterung. Tabellen werden nach Zeit in Abschnitte geteilt (Hypertable) und ältere Abschnitte automatisch komprimiert. Verlauf, Verbrauch, Dashboards, Berichte, Auslastung, Aufbewahrung, REST-API und MCP funktionieren wie bei PostgreSQL, die Grafana-Dashboards für PostgreSQL passen ebenfalls. Getestet mit TimescaleDB 2.32.3 auf PostgreSQL 18.7, nötig ist mindestens 2.14. Der Typ „PostgreSQL“ bleibt unverändert.
  - **Platz:** gemessen 10–15 statt 184 Byte je Wert (864.000 Werte, 40 Variablen, Zeilenformat), der Verlauf bleibt gleich schnell oder schneller.
  - **Einstellungen:** „Komprimieren nach (Tage)“ (Standard 7, 0 = aus) und „Abschnittslänge (Tage)“ (Standard 7). Änderungen übernimmt der Collector in die Datenbank, eine neue Abschnittslänge gilt für neue Abschnitte. Komprimiert wird im Hintergrund von der Datenbank selbst, erst wenn ein ganzer Abschnitt alt genug ist.
  - **Aufbewahrung:** Verdichten geht auch in komprimierten Abschnitten. „Löschen nach“ entfernt nur ganze Abschnitte, einzelne Werte bleiben dadurch bis zu eine Abschnittslänge länger.
  - **Docker-Image:** `timescale/timescaledb:latest-pg18`. Die Ausgabe mit `-oss` im Namen kann nicht komprimieren, der Verbindungstest weist darauf hin. Die Erweiterung schaltet der Collector in der Datenbank selbst ein, sofern der Benutzer das darf.
  - **Vorhandene Tabellen:** Eine Tabelle vom Typ „PostgreSQL“, die schon Werte enthält, wird nicht automatisch umgebaut. Entweder einen anderen Tabellennamen wählen oder bei angehaltenem Schreiben einmalig ausführen (Sicherung vorher, sperrt die Tabelle): `ALTER TABLE messwerte DROP COLUMN id; SELECT create_hypertable('messwerte', 'zeit', chunk_time_interval => INTERVAL '7 days', create_default_indexes => false, migrate_data => true);`
  - Schnittstellen (nur ergänzt): Typ `timescaledb` in `GET /api/v1/targets` und MCP `list_databases`.
- **InfluxDB 3.x (Core und Enterprise) als Datenbank:** neuer Typ „InfluxDB 3.x“ unter Datenbanken (URL mit Port 8181, Datenbank, API-Token). Verlauf, Verbrauch, Dashboards, Berichte, Auslastung, REST-API und MCP funktionieren wie bei den anderen Datenbanken. Getestet mit InfluxDB 3 Core 3.12.4, Enterprise ist ungetestet. „InfluxDB 2.x“ bleibt unverändert, Daten werden nicht übernommen.
  - **Lange Zeiträume mit Core:** Core lässt je Abfrage nur 432 Dateien zu (rund 72 h). Der Collector fragt längere Zeiträume in Abschnitten ab und rechnet sie exakt zusammen. Gemessen mit 173.000 Zeilen über 60 Tage: 4 s für 1 Variable, 9 s für 20.
  - **Schreiben:** gemessen rund 20.000 Werte/s. InfluxDB 3 bestätigt jeden Stapel erst nach bis zu 1 s, deshalb zeigt die Schreiblast in der Diagnose hier höhere Werte als bei anderen Datenbanken.
  - **Aufbewahrung:** „Werte behalten (Tage)“ gilt nur beim Anlegen der Datenbank, Core kann die Dauer später nicht ändern. Verdichten alter Werte ist nicht möglich, weil InfluxDB 3 keine einzelnen Werte löscht.
  - **Grenzen von Core:** 5 Datenbanken, 2000 Tabellen, 500 Spalten je Tabelle. Eine Verbindung mit mehr Variablen auf mehrere Measurements aufteilen; was nicht passt, wird als verworfen gezählt und gemeldet.
  - Wechselt eine Variable den Typ (z. B. Zahl zu Text), lehnt InfluxDB 3 nur diesen Wert ab, die übrigen werden geschrieben. Eine Variable darf nicht `time` heißen.
  - Die fertigen Grafana-Dashboards gibt es für InfluxDB 3 noch nicht (die vorhandenen verwenden Flux). Die Umgebungsvariablen `INFLUX_*` legen weiterhin InfluxDB 2.x an.
  - Schnittstellen (nur ergänzt): Typ `influxdb3` in `GET /api/v1/targets` und MCP `list_databases`.
- **Siemens SENTRON PAC (Messgeräte 7KM):** Gerätevorlagen für PAC2200/PAC2200CLP, PAC3200/PAC3200T, PAC3120/PAC3220, PAC4200, PAC4220, PAC5100/PAC5200, PAC3100, PAC1020 und 7KT PAC1600 (7KT1651/52, 7KT1661/62, 7KT1665/66), wählbar bei *Modbus TCP* und *Modbus RTU*. **Variablen suchen** listet Spannungen, Ströme, Leistungen, Leistungsfaktor, Frequenz und je nach Gerät THD, Unsymmetrie, Neutralleiterstrom, Tarif, Betriebsstunden und die Energiezähler (in kWh/kvarh/kVAh). Registerlisten nach Siemens-Handbuch, noch nicht an echter Hardware geprüft.
  - PAC5100/PAC5200 liefern Energie nur als Zählimpulse: Energie in kWh = `impulse_bezug` × `energie_je_impuls` / 1000 (Formel-Variable).
  - REST-API und MCP: keine Änderung nötig, die Vorlagen erscheinen dort automatisch (`list_connection_types`, `browse_connection`).

### Dokumentation
- [Vorstellungsvideo auf YouTube](https://www.youtube.com/watch?v=XSsuayWTrSs) in README und Wiki (Deutsch und Englisch) verlinkt.
- README und Wiki (Deutsch und Englisch) um InfluxDB 3, TimescaleDB und Siemens SENTRON PAC ergänzt.

### Verbessert
- **Modbus: weniger Anfragen bei Geräten mit Lücken in der Registerliste.** Lehnt ein Gerät einen Block wegen nicht belegter Register ab (z. B. Siemens PAC), liest der Collector jetzt die lückenlosen Teilblöcke, statt dauerhaft jeden Wert einzeln abzufragen. Geräte, die nur einen Wert je Anfrage erlauben (z. B. KEBA), werden wie bisher einzeln gelesen.
- **Weboberfläche bei großen Anlagen und vielen Nutzern:** Mit 100 Steuerungen, 5.000 Variablen im 1-s-Takt und 50 gleichzeitigen Nutzern brauchte eine Live-Abfrage des Dashboards über 1 s, und einzelne Lesezyklen verspäteten sich um bis zu 2 s.
  - Dashboards bauen die Liste aller Variablen nicht mehr bei jeder Live-Abfrage neu auf, sondern nur nach einer Änderung der Konfiguration.
  - Der Live-Status (`/api/status`) wird höchstens einmal je Sekunde erzeugt und an alle offenen Browser verteilt, nach Start, Stopp oder Änderung sofort neu. Die Verbindungsliste (`/api/connections`) wird nur nach Änderungen neu erzeugt.
  - Verlaufslinien, Kurven, Balken, Heatmaps und Zeitleisten eines Dashboards (`/api/dashboards/{id}/spark`) gelten 30 s für alle Betrachter gemeinsam, Fehler 10 s. Die Rechte werden weiterhin bei jedem Aufruf geprüft.
  - Status, Verbindungsliste, Verlauf, Ansichten und Dashboard-Verläufe gehen mit gzip an Browser und Programme, die das anbieten.
  - Ruhende Browser-Verbindungen bleiben 75 s statt 5 s offen. Die Statusabfrage der Verwaltungsseite pausiert im Hintergrund und startet nicht erneut, solange die letzte noch läuft.
  - **SQL Server:** Neue Tabellen im Zeilenformat bekommen einen Index, aus dem der Verlauf allein beantwortet wird. Bisher las SQL Server für eine Verlaufskurve oft die ganze Tabelle (7 Mio. Zeilen: 0,9 s, jetzt 0,05 s), unter Last warteten Dashboards bis zu 50 s. Der Index belegt etwa 17 % mehr Platz als bisher. **Bestehende Tabellen** werden nicht automatisch geändert. Einmalig außerhalb der Hauptzeit ausführen (dauert bei großen Tabellen, blockiert währenddessen das Schreiben, der Collector puffert so lange): `CREATE INDEX [ix_messwerte_feld_zeit] ON [messwerte] (measurement, feld, zeit) INCLUDE (verbindung, wert_num) WITH (DROP_EXISTING = ON);`
  - Felder und Adressen sind unverändert, REST-API (`/api/v1`) und MCP ebenfalls.

### Behoben
- **Umlaute bei Einrichtungscode und Anmeldung:** Ein Einrichtungscode mit Umlauten ergab einen Serverfehler (500) statt „Einrichtungscode falsch“. Dasselbe galt bei gesetztem `WEBUI_PASSWORD` für Benutzernamen und Passwörter mit Umlauten.
- **Windows-Dienst:** Beendet sich der Dienst beim Start mit einem Fehler, startet Windows ihn jetzt nach 5 Sekunden neu (bisher nur nach einem Absturz). Eine nicht schreibbare Meldung im Windows-Ereignisprotokoll verhindert den Start nicht mehr, und Startfehler stehen in `datacollector.log`. Bereits installierte Dienste bekommen den Neustart erst, wenn der Dienst neu installiert wird (`--service-install`).

### Sicherheit
Befunde der Prüfung vor v0.31.0 (kein kritischer oder hoher, 1 × mittel, 4 × niedrig), bis auf Pillow behoben:
- **InfluxDB 3 (mittel):** Antworten beim Schreiben, Anlegen der Datenbank und Verbindungstest haben jetzt eine Grenze für Zeit und Menge. Bisher konnte eine Gegenstelle, die endlos sendet (falsche URL, fremder Server), den Speicher des Collectors füllen. Betraf keine veröffentlichte Version.
- **Anmeldung (niedrig):** Nicht speicherbare Zeichen im Benutzernamen (einzelne Surrogate) ergeben „falsche Zugangsdaten“ statt eines Serverfehlers (500) und zählen als Fehlversuch.
- **Modbus (niedrig):** Eine Gerätevorlage mit falschem Datentyp über die API stoppt das Lesen nicht mehr. Auswahlfelder einer Verbindung nehmen keine Listen und Objekte mehr an (400).
- **OPC UA (niedrig):** Eine nicht übertragbare NodeId (z. B. Namensraum über 65535) betrifft nur noch ihre Variable und nicht mehr die Sammelabfrage der ganzen Verbindung.
- **Offen (niedrig):** Pillow 13.0.0 hat eine bekannte Schwachstelle (CVE-2026-137940) in einer Funktion, die der Collector nicht verwendet. Eine korrigierte Version gibt es noch nicht.

### Intern
- **Abhängigkeiten aktualisiert:** s7commplus 0.10.0, python-snap7 3.9.0, asyncua 3.0, smbprotocol 1.18, mcp 2.4, Docker-Image auf Python 3.15, GitHub-Action für Releases 3.1.0.
  - **S7CommPlus:** Laut Hersteller der Bibliothek funktioniert die Anmeldung mit Passwort jetzt an jeder S7-1200 G2, und eine S7-1200 mit Firmware V4.0 lässt sich verbinden.
  - **SMB-Sicherungsziel:** Antworten des Servers müssen signiert bzw. verschlüsselt sein, wenn die Sitzung das verlangt (Sicherheitskorrektur in smbprotocol, GHSA-mprw-c765-93mh).
  - **OPC UA:** Lesen und „Suchen ab NodeId“ an asyncua 3.0 angepasst. Adressen und Konfiguration sind unverändert, REST-API und MCP ebenfalls.
- **Windows-Bau:** Der Selbsttest der EXE prüft die Datenbanktypen jetzt nach Namen statt nach Anzahl. Mit InfluxDB 3 schlug er sonst fehl.
- **`app/main.py` aufgeteilt:** Die rund 3.100 Zeilen liegen jetzt nach Themen getrennt in `app/web/` (Anmeldung, Verbindungen, Variablen, Datenbanken, Verlauf, Dashboards usw.), `main.py` baut daraus nur noch die App zusammen. Die Routen für HTML-Seiten sind in einer Tabelle zusammengefasst (`app/web/pages.py`), Pfade dort laufen über `pathlib`. Module und Funktionen sind kommentiert. Keine Änderung an Adressen, REST-API, MCP, Konfiguration oder Verhalten.
- **Code kommentiert:** Module und Funktionen in `app/` (Python und Oberfläche) und in der Android-App haben jetzt kurze deutsche Kommentare zu Zweck und Hintergrund. Nur Kommentare, kein geändertes Verhalten; REST-API und MCP sind unverändert.

## [0.30.0] – 2026-12-22

Keine inkompatiblen Änderungen (kein BREAKING). Bestehende Installationen bleiben unverändert.

### Neu
- **Auslastung der Datenbanken:** Die Diagnose-Seite zeigt je Datenbank den belegten Speicher, das Wachstum pro Tag und eine Schätzung, wann sie voll ist, dazu Schreiblast (Anteil der Zeit, in der geschrieben wird) und Schreibdauer. Der belegte Speicher steht auch im Reiter Datenbanken.
  - Grenze: interne Datenbank = eingestellte Höchstgröße bzw. freier Speicher auf dem Datenträger; SQL Server = Express Edition (10 GB, ab SQL Server 2025 50 GB) oder Höchstgröße der Dateien. InfluxDB, PostgreSQL und MariaDB melden nur die Größe, keine Grenze.
  - Abfrage alle 10 Minuten aus den Systemtabellen, mit Zeitgrenze; gestörte Datenbanken werden nicht zusätzlich abgefragt. Fehlt das Recht (z. B. InfluxDB-Token nur mit Schreibrecht), steht das in der Anzeige, das Schreiben läuft normal weiter. MariaDB zählt nur Tabellen, die der Benutzer sehen darf. InfluxDB 1.x meldet keine Größe.
  - Benachrichtigung „Datenbank fast voll“ ab einstellbarem Füllstand (Reiter Benachrichtigung, Standard 90 %, 0 = aus) mit Schätzung und Entwarnung. Gilt bei fester Grenze: SQL Server (Express Edition, Höchstgröße der Dateien) und freier Speicher bei der internen Datenbank; deren eingestellte Höchstgröße meldet nicht, weil dort planmäßig die ältesten Werte gelöscht werden. Erscheint auch in `GET /api/v1/alarms` (Art `fault`) und damit in der Android-App.
  - Schnittstellen (nur ergänzt): `GET /api/v1/targets` und MCP `list_databases`/`get_diagnostics` liefern zusätzlich `usage`; Prometheus: `datacollector_target_size_bytes`, `_size_limit_bytes`, `_busy_ratio`, `_write_duration_seconds`.
- **Interne Datenbank (SQLite) als Schreibziel:** Messwerte landen ohne eigenen Datenbankserver in einer Datei im Datenordner (Standard `messwerte.db` neben `collector.db`). Verlauf, Verbrauch, Dashboard-Sparklines, Berichte, REST-API/MCP (`get_history`, `get_summary`, `list_stored_variables`) und Aufbewahrung/Verdichtung funktionieren wie bei den anderen Zielen, mit denselben Grenzen für gleichzeitige Abfragen und 30 s Zeitgrenze je Leseabfrage. Gedacht für den Einstieg und kleine bis mittlere Anlagen; für viele Variablen im Sekundentakt über Jahre bleiben InfluxDB, PostgreSQL oder SQL Server die bessere Wahl.
  - Kompaktes Format (Tabellen `serien` und `werte`, Zeit in ms UTC), gemessen ca. 26 Byte je Wert: 1,3 Mio. Werte (50 Variablen, 3 Tage im 10-s-Takt) = 34 MB; Verlauf aller 50 Variablen über 3 Tage 0,3 s, exakte Min/Max 0,2 s. Ein erneut geschriebener Wert (gleiche Reihe, gleicher Zeitpunkt, z. B. aus dem Puffer) ersetzt den alten statt doppelt zu landen.
  - **Höchstgröße** (Standard 1024 MB): Ist sie erreicht, löscht das Ziel die ältesten Werte, bis wieder 10 % frei sind (die letzte Stunde bleibt immer), gibt den Platz in der Datei frei und meldet es im Protokoll. 0 = unbegrenzt.
  - **Aufbewahrung ab Werk eingeschaltet:** Rohwerte 30 Tage, danach 5-min-Mittel, ab 365 Tagen Stundenmittel, nichts wird nach Alter gelöscht (Zähler: Höchstwert, Text: letzter Wert je Intervall).
  - **Neuinstallation:** Gibt es beim ersten Start noch keine Verbindung und kein Ziel, legt der Collector „Interne Datenbank“ an, mit bestätigter Aufbewahrung. Das passiert nur einmal; wird das Ziel gelöscht, kommt es nicht wieder. Abschalten mit der Umgebungsvariable `INTERNAL_DB=0`. Mit `INFLUX_URL` wird wie bisher nur InfluxDB angelegt.
  - Dateiname nur als Name im Datenordner (keine Pfade, Endung `.db`/`.sqlite`/`.sqlite3`, nicht `collector.db`); neue Datei nur für den Collector-Benutzer lesbar (0600). Lesende Abfragen laufen über eine eigene, schreibgeschützte Verbindung.
  - Hinweis: Die Sicherung der Konfiguration enthält die Messwerte nicht (wie bei den anderen Datenbanken). In Docker liegt die Datei im Volume `/data`.
- **Neun neue Dashboard-Kacheln.** Alle passen sich der Kachelgröße an und funktionieren mit jeder Datenbank mit Verlauf, auch der internen. Bestehende Dashboards und Exporte bleiben unverändert.
  - **Energiefluss:** PV, Netz, Batterie (mit Ladestand), Haus und Wallbox mit Pfeilen in Flussrichtung. Vorzeichen je Wert umkehrbar; ohne eigene Variable wird der Hausverbrauch aus der Bilanz berechnet.
  - **Verbrauchsbalken:** je Stunde, Tag, Woche, Monat oder Jahr, 1 bis 60 Balken, Skala automatisch oder mit festem Min/Max, auf Wunsch mit dem gleich langen Zeitraum davor. Zähler zeigen den Verbrauch, andere Variablen den Mittelwert.
  - **Mehrere Kurven:** bis zu 6 Variablen in einem Diagramm mit Legende und aktuellem Wert.
  - **Zustands-Zeitleiste:** bis zu 8 Zeilen über 15 min bis 30 Tage mit Laufzeit und Anzahl der Starts, Schaltschwelle einstellbar (z. B. Leistung über 100 W = ein). Wurde innerhalb eines Zeitrasters (Zeitraum/480, höchstens 5 min) geschaltet, ist die Laufzeit anteilig gerechnet (≈) und die Zahl der Starts eine Mindestzahl (≥). Fehlen Werte (Verbindung weg), bleibt der Abschnitt schraffiert, statt „läuft weiter“ zu zeigen.
  - **Heatmap:** Mittel je Wochentag und Stunde über 1 bis 12 Wochen.
  - **Füllstand, Statuslampe** (Farbe, Texte, Umkehrung einstellbar) und **Offene Alarme** (nur Variablen des Dashboards oder alle; Betrachter sehen bei Störungen keine Fehlertexte).
  - **Anlagenbild mit Werten:** eigenes Bild (PNG, JPEG, WebP, GIF, SVG, höchstens 2 MB, 20 Bilder) hochladen und Werte per Tippen platzieren. Bilder sind in Sicherung und Export enthalten; nicht mehr verwendete werden nach einem Tag gelöscht. SVG mit Skripten, Links, externen Verweisen oder DOCTYPE wird abgelehnt, ausgeliefert wird mit CSP `sandbox`; Betrachter erreichen nur Bilder freigegebener Dashboards.
  - **MCP und API:** `save_dashboard`/`list_dashboards` kennen alle Kacheltypen. `/api/dashboards/{id}/live` liefert bei Kacheln mit mehreren Variablen `items`, bei Alarmen `alarms`; `/api/dashboards/{id}/spark` zusätzlich `extra` (Balken, Heatmap, Zeitleiste). Bild hochladen: `POST /api/dashboards/images` (Schreib-Token), nicht über MCP.
  - Die Datenbank-Abfragen eines Dashboards laufen nacheinander und belegen damit nur einen Platz der Grenze aus v0.29.0. Balken, Heatmap und Zeitleiste werden 1 bis 30 Minuten zwischengespeichert, gemeinsam für alle Betrachter. Gemessen mit 30 datenbankgestützten Kacheln und 85 Tagen Daten: InfluxDB 2.7 (14 Mio. Werte) 3,8 s beim ersten Aufruf, danach 0,3 s; PostgreSQL (4,4 Mio. Werte) 5,7 s, danach 0,9 s.
- Dashboards: Zeiträume 12 h, 2, 3 und 30 Tage auch für Verlaufslinien.
- **InfluxDB: Verlauf von Ein/Aus-Variablen (Bool) deutlich schneller**, auch im Reiter Verlauf: InfluxDB zählt die Werte je Raster selbst, statt jeden Einzelwert zu lesen (8 Variablen, 7 Tage im 10-s-Takt: 17 s → 0,5 s).
- MCP `save_dashboard`: Kacheln behalten beim Ersetzen ihre `id` (vorher neue IDs, das Android-Widget verlor dadurch seine Auswahl).
- Android-Widget: bietet nur Kacheln mit genau einer Variable an.
- **Info-Button** oben rechts in der Oberfläche: zeigt die Änderungen der laufenden Version aus dem mitgelieferten `CHANGELOG.md` (auch ohne Internet), dazu einen Link auf alle Versionen auf GitHub. Ist eine neuere Version bekannt, steht der Hinweis darauf mit im Fenster. Neuer Endpunkt `GET /api/changelog` (Bearbeiter und Admin). `CHANGELOG.md` liegt dafür jetzt im Docker-Image, in der Windows-EXE und bei der Linux-Installation bei.

### Geändert
- **Festplatten-Puffer für große Anlagen:**
  - **Freier Speicherplatz:** Der Puffer lässt auf dem Datenträger eine Reserve frei (1 GB, auf kleinen Datenträgern 5 %), weil dort auch die Konfiguration liegt. Reicht der Platz nicht für die eingestellte Größe, verwirft er vorher die ältesten Werte. Füllstand und Warnung („Warnen ab“) beziehen sich dann auf den tatsächlich verfügbaren Platz. Zusätzliche Störmeldung „Speicherplatz im Datenordner“, wenn weniger als das Doppelte der Reserve frei ist. Der Reiter Datenbanken zeigt den freien Platz und einen Hinweis, wenn die eingestellte Größe nicht passt.
  - **Datei wird verkleinert:** Ist der Puffer leer, gibt die Datei ihren Platz wieder frei (gemessen: 30 GB in 4,5 s, das Lesen der Geräte läuft weiter). Gilt auch für große leere Dateien aus älteren Versionen.
  - **Schneller Start:** Beim Start werden nicht mehr alle Datensätze gezählt (gemessen mit 200 Mio. Datensätzen, 30 GB: 0,01 s statt 18 s).
  - Ist der Puffer voll, werden die ältesten Werte in kleinen Schritten verworfen statt 5 % auf einmal.
  - Bestehende Puffer-Dateien laufen ohne Umwandlung weiter.
  - Schnittstellen (nur ergänzt): `buffer_mb`, `buffer_limit_mb` und `buffer_disk_limited` in `GET /api/v1/targets` (`usage`) und MCP `list_databases`/`get_diagnostics`; Prometheus `datacollector_target_buffer_limit_bytes`. `buffer_pct` bezieht sich auf `buffer_limit_mb`, das nur bei knappem Speicherplatz unter der eingestellten Größe liegt.

### Behoben
- Ließ sich der Festplatten-Puffer nicht beschreiben (z. B. Datenträger voll), gingen die Werte sofort verloren. Sie bleiben jetzt im Speicher (bis 200 000 je Datenbank) und werden später erneut gesichert.
- Ein Fehler beim Löschen aus der Puffer-Datei konnte den Schreib-Thread der Datenbank bis zum Neustart beenden.

### Sicherheit
Befunde der Prüfung vor v0.30.0 (kein kritischer oder hoher, 1 × mittel, 7 × niedrig):
- **S1 (mittel), interne Datenbank:** Ein einziger Wert mit falscher Uhrzeit (z. B. 1970 oder in der Zukunft, wenn die Systemuhr einmal falsch ging) konnte beim Erreichen der Höchstgröße dazu führen, dass fast alle Werte gelöscht wurden. Gekürzt wird jetzt nach Menge statt nach Zeitspanne. Gemessen mit 2,6 Mio. Werten über 60 Tage und je einem Ausreißer: Es bleiben 42 Tage wie ohne Ausreißer (vorher 1 Stunde bzw. nichts). Werte aus der Zukunft löscht der Collector nie wegen der Größe, er weist im Protokoll darauf hin.
- **S2, Anlagenbild:** SVG-Dateien werden gegen eine Liste erlaubter Elemente geprüft statt gegen eine Verbotsliste, dazu Stilangaben in allen Attributen und Verarbeitungsanweisungen (`xml-stylesheet`). Zusatzdaten von Inkscape, Illustrator, Visio usw. sind weiter erlaubt. Bilder werden zusätzlich als Download ausgeliefert (`Content-Disposition: attachment`), in der Kachel ändert sich nichts. Schon gespeicherte Bilder bleiben.
- **S3, InfluxDB:** Die Größenabfrage (`/metrics`) hat jetzt eine wirksame Zeitgrenze und liest höchstens 50 MB; eine endlose Antwort konnte die Auslastungsanzeige aller Datenbanken anhalten.
- **S4, interne Datenbank:** Sie lässt auf dem Datenträger dieselbe Reserve frei wie der Puffer (1 GB, auf kleinen Datenträgern 5 %). Ist die Reserve erreicht, ersetzen neue Werte die ältesten, die Datei wächst nicht weiter. `usage.limit_bytes` (API, MCP, Prometheus) berücksichtigt die Reserve.
- **S5, Festplatten-Puffer:** Reicht der Platz auch nach dem Verwerfen nicht für die neuen Werte, bleiben die gespeicherten jetzt erhalten.
- **S6, interne Datenbank:** Jede Datei kann nur ein Ziel verwenden (`POST`/`PUT /api/targets` antworten sonst mit 400; beim Import wird das vorhandene Ziel übernommen). Unter Windows reservierte Namen wie `nul.db` werden abgelehnt.
- **S7:** Pillow steht jetzt ausdrücklich in `requirements.txt`, damit Updates gemeldet werden. **Offen (niedrig):** Für CVE-2026-137940 in Pillow 13.0.0 gibt es noch keine korrigierte Version; die betroffene Funktion nutzt der Collector nicht.
- **S8, Anlagenbilder:** Alle Bilder zusammen dürfen höchstens 20 MB groß sein (vorher bis 40 MB), weil sie in jeder Sicherung stecken. Vorhandene Bilder und Exporte mit mehr bleiben verwendbar.

## [0.29.0] – 2026-12-22

Keine inkompatiblen Änderungen (kein BREAKING). Zwei Verhaltenshinweise: Bei SQL im Zeilenformat mit „Eine Tabelle für alle Werte“ erscheinen Werte unter einem früheren Measurement-Namen nicht mehr automatisch im Verlauf (abrufbar über `measurement`), und `collector.db` läuft im WAL-Modus (nicht im laufenden Betrieb von Hand kopieren). Für bestehende SQL-Tabellen den neuen Index auf `zeit` einmalig anlegen (Befehle unter „Geändert“).

### Neu
- **Datenbanken per MCP und REST-API auswerten, nur lesend** (z. B. „Schau dir die Wärmepumpe der letzten 2 Wochen an“):
  - MCP `get_summary` bzw. `GET /api/v1/summary`: alle Variablen einer Verbindung in einem Aufruf mit exaktem Min/Max samt genauem Zeitpunkt des ersten Auftretens, Mittel und Anzahl im Zeitraum (Standard 7 Tage, max. 200 Variablen). Zähler zusätzlich mit `increase` (höchster minus niedrigster Stand), Variablen mit „nur bei Änderung“ mit `on_change` (Mittel ist dann nicht zeitgewichtet).
  - MCP `list_stored_variables` bzw. `GET /api/v1/stored`: was zu einer Verbindung wirklich in der Datenbank liegt, auch gelöschte oder umbenannte Variablen (`configured: false`). Diese lassen sich mit `get_history(measurement=…)` bzw. `/api/v1/history?measurement=…` abfragen, auch für eine Verbindung, die es nicht mehr gibt (alter Name + Measurement).
  - `/api/v1/history?agg=minmax`: je Zeitraster zusätzlich echtes Minimum, Maximum und Anzahl sowie `stats` über den ganzen Zeitraum. Ohne `agg` bleibt die Antwort wie bisher.
- `/api/status` konnte kurz nach dem Start einer Verbindung mit Fehler 500 antworten („dictionary changed size during iteration“), ebenso die Diagnose.
- REST-API: Datenbank-Abfragen (`/history`, `/summary`, `/stored`, `/consumption`) höchstens 120 je Token und Minute (danach 429, wie `/mcp`); `/api/history` der Oberfläche höchstens 50 Felder je Abfrage. Fehlermeldungen von Verlauf und Verbrauch maskieren Zugangsdaten.
- Alle neuen Werkzeuge lesen nur (Lese-Token genügt) und ändern oder löschen nichts in den Datenbanken. Abfragen sind parametrisiert (SQL) bzw. maskiert (Flux).

### Geändert
- **Verlauf aus InfluxDB deutlich schneller** (auch Verlauf in der Oberfläche): Mittel/Min/Max je Raster rechnet jetzt InfluxDB selbst; nur Text- und Bool-Felder gehen den bisherigen Weg. Gemessen 14 Tage im 10-s-Takt: 10 Variablen 10,4 s → 0,4 s, Min/Max für 50 Variablen 30 s (Zeitgrenze) → 1,0 s.
- **SQL im Zeilenformat:** Verlaufs- und Verbrauchsabfragen filtern nach Measurement und nutzen den Index (measurement, feld, zeit). Letzte Stunde aus 2,4 Mio. Zeilen: MariaDB 1,2 s → 0,03 s, PostgreSQL 0,09 → 0,02 s. Bei „Eine Tabelle für alle Werte“ erscheinen Werte unter einem früheren Measurement-Namen nicht mehr automatisch im Verlauf (wie schon bei InfluxDB); abrufbar bleiben sie über `measurement`.
- **Aufbewahrung/Verdichtung (SQL):** Neue Tabellen bekommen einen Index auf `zeit`, damit Verdichten und Löschen nicht jeden Tagesabschnitt mehrfach die ganze Tabelle lesen. Für **bestehende Tabellen** einmalig anlegen (dauert bei großen Tabellen, am besten außerhalb der Hauptzeit): PostgreSQL `CREATE INDEX IF NOT EXISTS "iz_<tabelle>" ON "<tabelle>" (zeit);`, MariaDB `` CREATE INDEX iz_zeit ON `<tabelle>` (zeit); ``, SQL Server `CREATE INDEX [iz_<tabelle>] ON [<tabelle>] (zeit);`. MSSQL schreibt verdichtete Werte jetzt per Bulk Copy statt Zeile für Zeile (kürzere Sperren); scheitert Bulk Copy, wird der Abschnitt zurückgerollt und per INSERT geschrieben.
- **Konfiguration (`collector.db`) im WAL-Modus** mit `synchronous=NORMAL`: Speichern von Zählerständen, Formelzuständen und Sitzungen hält die Lese-Threads nicht mehr auf. Neben `collector.db` liegen dadurch im Betrieb `collector.db-wal` und `-shm`; wer die Datei von Hand kopiert, sollte den Collector vorher stoppen oder die eingebaute Sicherung nutzen (Sicherungen bleiben eine einzelne Datei). Geht WAL nicht (z. B. Netzlaufwerk), bleibt es beim bisherigen Modus mit Hinweis im Log.
- Variablenliste je Verbindung wird zwischengespeichert statt in jedem Lesezyklus neu gelesen (bei 1000 Variablen 14 ms → ~1 ms je Zyklus); verworfen bei jeder Änderung an Variablen/Verbindungen, Import und Wiederherstellen.
- SQL-Spaltenformat: Verlauf fragt alle Variablen in einer Abfrage ab statt einer je Variable. InfluxDB: Schreiben nutzt die Verbindung weiter (Keep-Alive statt neuer Verbindung je Stapel).
- **MCP `get_history`:** Min/Max in `stats` sind jetzt die echten Extremwerte aller gespeicherten Werte (bisher aus den Mittelwerten je Raster, kurze Spitzen gingen dabei verloren), dazu `min_time`/`max_time` und `n` = Anzahl gespeicherter Werte. Neu `min_max=true` liefert Punkte als `[Zeit, Mittel, Min, Max]`.

### Sicherheit
Sicherheitsprüfung vor dem Release (Fable): kein kritischer und kein hoher Befund, `pip-audit` bis auf S6 ohne bekannte Schwachstellen. Alle Befunde bis auf S6 sind behoben.
- **Gleichzeitige Datenbank-Abfragen begrenzt** (mittel, S1). Viele parallele Verlaufs-/Übersichts-Abfragen gegen eine hängende Datenbank konnten alle anderen Anfragen minutenlang blockieren (gemessen 29 s). Jetzt höchstens 8 gleichzeitig insgesamt und 3 je Benutzer/Token (`/api/v1`, MCP, `/api/history`, Verbrauch, Ansichten, Dashboard); darüber Warten bis 20 s, dann 429 mit `Retry-After`.
- **PostgreSQL: Zeitgrenze für Abfragen** (mittel, S2). Lese-Abfragen brechen nach 30 s ab (`statement_timeout`), wie bei MSSQL und MariaDB; die Verdichtung ist nicht betroffen.
- **Gesamtfrist je Abfrage** (niedrig, S3). Ein Aufruf (z. B. `/summary` mit 200 Variablen) darf höchstens 60 s dauern, danach 504. InfluxDB merkt sich Text-/Bool-Felder einen Tag und fragt sie zusammen ab, statt jedes Feld einzeln zu probieren.
- **Hochgeladene `collector.db` von Hand kopiert** (niedrig, S4). Eine im laufenden Betrieb kopierte Datei (WAL-Modus) hinterließ beim Hochladen/Wiederherstellen `-wal`-/`-shm`-Reste, und eine Sicherung mit anderer Seitengröße scheiterte mit „attempt to write a readonly database“. Reste werden entfernt, andere Seitengrößen umgewandelt.
- **Letzte Änderungen bei Stromausfall** (niedrig, S5). Mit `synchronous=NORMAL` konnten nach einem Stromausfall die letzten Änderungen fehlen, auch ein Token-Widerruf. Nach Sicherheitsänderungen (Token widerrufen, Benutzer sperren/löschen, Passwort/Rolle ändern, Sitzungen beenden) wird jetzt sofort auf die Platte geschrieben.

### Offene Punkte (Sicherheit)
- **S6:** Pillow 13.0.0 hat eine bekannte Schwachstelle (CVE-2026-137940, niedrig). Die betroffene Funktion nutzt der Collector nicht; ein korrigiertes Pillow-Release gibt es noch nicht, Update folgt, sobald verfügbar.

### Abhängigkeiten
- Dependabot #63–#68 gebündelt: `uvicorn[standard]` 0.56 → 0.58, `bacpypes3` 0.1 → 0.2 (weiter MIT; BACnet-Tests mit lokalem Testgerät grün). GitHub Actions: `upload-artifact` v4 → v7.0.2, `upload-pages-artifact` 5.0.1, `action-gh-release` v2 → v3.0.6, `build-push-action` v6 → v7.4.0 (alle nur Umstieg auf Node 24, keine genutzten Eingaben entfallen), weiter auf Commit-SHAs gepinnt.

## [0.28.4] – 2026-12-19

Sicherheits-Patch nach einer externen Prüfung (Gemini) von v0.28.3, Befunde am Code nachgeprüft. Keine inkompatiblen Änderungen (kein BREAKING).

**Verhaltenshinweis HTTP/REST (JSON):** Steht im Variablen-Pfad eine volle URL auf einen *anderen* Host als die Basis-URL (oder `http://` bei einer `https://`-Basis-URL), wird sie jetzt **per GET, ohne Body und ohne Anmeldung, zusätzliche Header und Cookies** der Verbindung abgefragt. Bisher gingen Methode, Body und Zugangsdaten mit. Braucht dieser andere Host eine Anmeldung, dafür eine eigene Verbindung anlegen. URLs auf demselben Host funktionieren unverändert.

### Sicherheit
- **HTTP/REST (JSON): Zugangsdaten an fremde Hosts** (mittel bis hoch, F-01). Mit einer vollen URL im Variablen-Pfad (Bearbeiter-Konto oder Schreib-Token, z. B. MCP `add_variables`) ließen sich Passwort, Bearer-Token und eigene Header wie `X-Api-Key` der Verbindung an einen beliebigen Server schicken. Jetzt gehen sie nur noch an den Ursprung der Basis-URL (Schema, Host, Port; `http` → `https` auf demselben Host zählt dazu), siehe Verhaltenshinweis oben.
- **Weiterleitungen (alle HTTP-Quellen):** Leitet ein Gerät auf einen anderen Host oder von `https` auf `http` um, entfernt der Collector jetzt neben `Authorization` auch die eigenen Zusatz-Header; Digest beantwortet keine Anmeldeaufforderung des fremden Hosts mehr (niedrig). Umleitungen `http` → `https` auf demselben Host funktionieren weiter.
- **Sperre bei HTTP-Basic umgehbar** (mittel, F-02). Eine gültige Basic-Anmeldung, z. B. mit einem Betrachter-Konto, setzte den Fehlversuchs-Zähler der IP zurück; so ließen sich unbegrenzt Passwörter für andere Konten raten (gemessen 57 Fehlversuche auf `admin` ohne Sperre). HTTP-Basic zählt jetzt wie die Anmeldeseite je IP (20) **und** je Benutzer (5); eine erfolgreiche Anmeldung löscht nur den eigenen Benutzer-Zähler, nicht den der IP (gilt auch für die Anmeldeseite). Eine Sperre per Basic steht einmal je Sperrzeit im Log und im Änderungsprotokoll.
- **Sperre je Benutzer mit Domänen-Präfix umgehbar** (niedrig, nur mit AD): `D1\admin`, `D2\admin` und `admin@domäne` zählen jetzt auf denselben Zähler wie `admin`, genauso normalisiert wie bei der Anmeldung.
- Abgelaufene Fehlversuchs-Einträge werden entfernt, höchstens 5000 werden gehalten (niedrig).
- **HTML in Faktor, Offset, Totzone und „Spätestens schreiben nach“** (niedrig bis mittel, F-04). Massenänderung (`…/variables/bulk-update`) und Schreibmodus (`write`, `write_patch`) nahmen beliebige Texte an, die gespeichert und ungefiltert in die Oberfläche eingesetzt wurden (HTML/CSS-Injektion durch Bearbeiter; Skripte blockte die CSP). Jetzt: Faktor/Offset endliche Zahl ±10^15, Totzone ≥ 0, „Spätestens schreiben nach“ 0 bis 10^7 s, Modus `immer`/`aenderung`, sonst HTTP 400; Intervall der Verbindungs-Massenänderung endlich. `None` in `write_patch` entfernt weiterhin eine Einstellung. Die Oberfläche maskiert diese Werte zusätzlich.
- **Verlauf und Verbrauch: Fehler 500 bei unsinnigen Zeiten** (niedrig, F-05). NaN/unendlich liefern jetzt 422, Beginn ≥ Ende, negative Zeiten und Zeiträume über 20 Jahre 400 (`/api/history`, `/api/history/consumption`, `/api/views/{id}/history`). Allgemein: Eine abgelehnte Eingabe mit NaN/Infinity ergab bei *jedem* Endpunkt 500 statt 422, weil die Fehlermeldung selbst kein gültiges JSON war.
- Aufbewahrung/Verdichtung (InfluxDB): `${` im Bucket-Namen wird wie bei den Verlaufsabfragen maskiert (niedrig, F-03).
- Wiederherstellen aus einer verschlüsselten Fern-Sicherung liest höchstens die erlaubte Größe, unabhängig von der Angabe im Zip-Kopf (Härtung).
- `pip-audit`: keine bekannten Schwachstellen.

Nicht übernommen aus der Prüfung (mit Begründung): Verbot voller URLs im Pfad (dokumentierte Funktion, wäre BREAKING; stattdessen Zugangsdaten an den Host gebunden), `allow_redirects=False` (bräche `http` → `https`), Sperre von Export/Import/Update für API-Tokens (Export enthält keine Geheimnisse, wäre BREAKING für Skripte), Android-Sperre über Mobilfunk (Kopplung warnt bereits bei `http://` außerhalb des LAN).

## [0.28.3] – 2026-12-18

Keine inkompatiblen Änderungen (kein BREAKING). Hinweis: PostgreSQL speichert NaN/unendlich nicht mehr (fehlender Wert wie bei den anderen SQL-Zielen).

### Behoben
- **SQL-Ziele blieben bei bestimmten Werten dauerhaft hängen** (mittel, Befund der Sicherheitsprüfung 0.28.2, schon vor 0.28.2). Lehnte die Datenbank einen Wert ab, scheiterte der ganze Stapel bei jedem Versuch erneut, der Puffer wuchs und nichts wurde mehr geschrieben. Jetzt:
  - NaN, ±unendlich und Zahlen außerhalb des Gleitkommabereichs (z. B. 10^400) werden nicht geschrieben (fehlender Wert), bei allen SQL-Zielen. Betroffen waren MSSQL und MariaDB (lehnen NaN/unendlich ab) und alle SQL-Ziele bei zu großen Ganzzahlen. In PostgreSQL landen NaN/unendlich damit ebenfalls nicht mehr in der Tabelle. Im Spaltenformat gilt das auch für Texte wie „nan“ in Zahlenspalten.
  - MSSQL: Texte werden nach UTF-16-Einheiten gekürzt, so wie `NVARCHAR` zählt. Bisher passten Texte mit vielen Emojis (über 500 bei `wert_text`, auch in Feld-, Verbindungs- und Einheitennamen) trotz Kürzung nicht in die Spalte.
  - Einzelne UTF-16-Surrogate (z. B. JSON `"\ud83d"` per MQTT/HTTP) werden durch „�“ ersetzt, NUL-Zeichen entfernt (Texte, Feldnamen, Tags). Bisher blockierten sie alle SQL-Ziele bzw. PostgreSQL.
  - **Allgemein:** Lehnt die Datenbank trotzdem einen Wert ab (z. B. ein CHECK-Constraint oder eine zu kurze Spalte in einer selbst angelegten Tabelle), teilt der Collector den Stapel, bis die betroffenen Datensätze gefunden sind, und verwirft nur diese. Sie erscheinen als „verworfen“ in der Datenbank-Anzeige, im Log und in der Diagnose; der Rest wird geschrieben. Verbindungs-, Rechte- und Tabellenfehler werden weiter gepuffert und wiederholt. Lässt sich aus einem Stapel gar nichts schreiben (z. B. eine Pflichtspalte ohne Standardwert in einer selbst angelegten Tabelle), wird nichts verworfen: Der Stapel bleibt im Puffer, und der Fehler wird angezeigt. Bricht die Verbindung mitten im Aufteilen ab, wird der schon geschriebene Teil nicht doppelt geschrieben. Bei MSSQL pausiert Bulk Copy nach einem abgelehnten Wert nicht mehr für 10 min.
- **MSSQL Bulk Copy:** Zeilen über ~8 KB (z. B. lange Tags) und leere Texte gehen per INSERT in derselben Transaktion, der Rest weiter per BCP. Bisher pausierte BCP dann für 10 min; leere Texte wären per BCP als `NULL` statt `''` angekommen (nur v0.28.2).
- **Speicher-Notbremse** von 200 000 auf 60 000 Werte gesenkt: Hängt der Schreib-Thread, lagert der Collector früher auf die Festplatte aus, bei einem harten Absturz gehen weniger Werte verloren (vor 0.28.2: 20 000).
- **S7CommPlus:** *Symbole neu laden* (Button, `POST …/reload-symbols`, MCP) lädt höchstens alle 10 s neu; häufigere Anfragen werden übersprungen (jedes Laden fragt alle Bausteine der SPS ab). Im Änderungsprotokoll steht der Aufruf jetzt als „Symboltabelle neu laden angefordert“.
- Durchsuchen und Symbole neu laden bei einer Verbindung, deren Plugin nicht geladen ist (z. B. fehlende Bibliothek), antworten mit 409 und Meldung statt mit einem internen Fehler (500).

## [0.28.2] – 2026-12-18

Keine inkompatiblen Änderungen (kein BREAKING).

### Behoben
- **MSSQL-Ziel kam bei vielen Werten nicht hinterher** (hoch, Issue #59). `pymssql` schreibt mit `executemany` Zeile für Zeile, die Schreibrate war also 1 ÷ Netzwerk-Rundlauf (gemessen ~140–300 Zeilen/s); bei 100 Verbindungen à 20 Variablen im Sekundentakt wuchs der Puffer ständig. Das MSSQL-Ziel schreibt jetzt per Bulk Copy (`bulk_copy`, BCP) im Zeilen- und Spaltenformat. Die Spaltenpositionen werden per Name aus `sys.columns` ermittelt (auch für selbst angelegte Tabellen und die nachträglich angehängte Spalte `einheit`), ohne `TABLOCK`, mit `CHECK_CONSTRAINTS`/`FIRE_TRIGGERS` (nur `INSERT`-Recht nötig). Ergebnis in der Tabelle identisch zu vorher. Lehnt der Server BCP ab (kein Verbindungsfehler), wird der Stapel per INSERT geschrieben, einmal geloggt und BCP nach 10 min erneut versucht. Lasttest 100 × 20 @ 1 s mit ~3 ms Rundlauf: vorher 283 Zeilen/s und wachsender Puffer, jetzt 2000/s stabil.
- **Nachschreiben vom Festplatten-Puffer war unter Last sehr langsam** (mittel, alle Ziele). Sobald etwas auf der Platte lag, schrieb jeder Lesezyklus jeder Verbindung einzeln in den Festplatten-Puffer (SQLite-Commit je Aufruf, aus vielen Threads gleichzeitig). Jetzt sammeln die Verbindungen immer im Speicher, der Schreib-Thread lagert gebündelt aus (Notbremse ab 200 000 Werten im Speicher). Nach 50 s Ausfall mit 100 000 gepufferten Werten war der Puffer in unter 10 s statt ~70 s abgebaut.

### Sicherheit
- Sicherheitsprüfung vor dem Release: kein kritischer Befund, `pip-audit` ohne bekannte Schwachstellen. Behoben (hoch, nur in dieser Version entstanden, nie veröffentlicht): Bei einem Ausfall des Ziels mit Rückstand im Festplatten-Puffer löste jeder Lesezyklus einen sofortigen Schreibversuch aus (gemessen ~90 statt 0,5 Verbindungs-/Anmeldeversuche pro Sekunde; bei falschem Passwort Anmeldeflut und Kontosperre). Während eines Ausfalls bleibt es jetzt beim 2-s-Takt.
  Ebenfalls behoben (mittel, ebenfalls nur in dieser Version entstanden): Griff die Notbremse für den Speicherpuffer, während gerade ein Stapel aus dem Speicher geschrieben wurde, konnten bis zu 5000 Werte doppelt geschrieben oder verloren werden. Und (niedrig) BCP setzt den Tabellennamen jetzt in Klammern, damit reservierte Namen wie `order` nicht auf INSERT zurückfallen.
  Offen (dokumentiert, nächste Version): NaN/±unendlich oder Texte, die SQL Server ablehnt, blockieren das MSSQL-Ziel dauerhaft statt verworfen zu werden (mittel, schon vor 0.28.2); ein harter Absturz verliert bis zu 200 000 Werte aus dem Speicher (niedrig); Zeilen über 8 KB gehen nur per INSERT-Fallback (niedrig).

Geprüft: MariaDB (PyMySQL fasst `executemany` zu einem mehrzeiligen INSERT zusammen, ~69 000 Zeilen/s) und PostgreSQL (psycopg 3 im Pipeline-Modus, ~87 000 Zeilen/s) sowie InfluxDB (ein HTTP-Request je Stapel) haben das Problem nicht.

## [0.28.1] – 2026-12-18

Keine inkompatiblen Änderungen (kein BREAKING).

### Behoben
- **S7CommPlus: veraltete Symboltabelle nach Download einer Multiinstanz** (hoch). Wurde nur der Code eines FB geladen, der als Multiinstanz in einem Instanz-DB steckt, erkannte die Prüfung auf Programmänderung das nicht (Instanz-DB behält Name, Nummer und Zeitstempel). Der Collector las dann veraltete Adressen: zuerst still falsche Werte (z. B. −1,0 statt 21,5), später „Datentyp … nicht lesbar“ bzw. „reads failed“. Jetzt:
  - Lesefehler oder Rohdaten falscher Länge bei einer symbolischen Variable laden die Symboltabelle einmal neu und lesen nur die betroffenen Variablen erneut (höchstens einmal pro Minute; unbekannte Adressen/Tippfehler lösen das nicht aus).
  - Neues Feld *Symboltabelle zyklisch neu laden (s)* (`catalog_refresh_s`, Standard 900, mindestens 60, 0 = aus) fängt auch Verschiebungen ohne Fehler ab.

### Neu
- Button **Symbole neu laden** an S7CommPlus-Verbindungen, Endpunkt `POST /api/connections/{id}/reload-symbols` und MCP-Werkzeug `reload_symbols` (Schreib-Token, Änderungsprotokoll). Lädt beim nächsten Lesezyklus neu, die Verbindung läuft weiter. Die Meldung „Datentyp … nicht lesbar“ verweist jetzt darauf statt auf „Verbindung neu starten“.

## [0.28.0] – 2026-12-17

Keine inkompatiblen Änderungen (kein BREAKING). Update wie gewohnt. Gespeicherte S7CommPlus-Adressen mit falsch dekodierten Umlauten werden beim ersten Start automatisch korrigiert.

### Behoben
- **S7CommPlus: nach einem Download in die SPS wurden still falsche Werte gelesen** (hoch). Der Collector merkt sich die Symboltabelle; nach einer geänderten Bausteinschnittstelle zeigte eine symbolische Adresse auf eine verschobene Variable (z. B. 40,0 statt 28,29), ohne Fehler. Jetzt prüft die Verbindung alle *Programmänderung prüfen alle (s)* (neues Feld, Standard 30, 0 = aus), ob sich die Bausteine geändert haben, lädt die Symboltabelle dann neu und meldet das im Log. Neue Variablen nach einem Download werden ohne Neustart gefunden.
- **S7CommPlus: Umlaute in Bausteinnamen** (hoch). „Mischer Fußbodenheizung1_DB“ erschien beim Durchsuchen als „Mischer FuÃ\x9fbodenheizung1_DB“ (Fehler in `s7commplus` 0.9.0: UTF-8 als Latin-1 gelesen), Adressen mit echtem „ß“ fanden das Symbol nicht. Die Namen werden jetzt repariert; bereits gespeicherte Adressen in der falschen Schreibweise werden beim Start einmalig korrigiert und beim Lesen weiterhin verstanden. **Hinweis:** Variablen*namen*, die so übernommen wurden (z. B. `Mischer_FuÃ_bodenheizung1_DB.VL_Soll`), bleiben unverändert, weil der Verlauf in der Datenbank unter diesem Feldnamen liegt; bei Bedarf umbenennen (neuer Verlauf unter dem neuen Namen).
- **S7CommPlus: Rohbytes statt Wert** (mittel). Liefert die Bibliothek für eine Variable nur Rohdaten (Datentyp ohne Umwandlung oder falsche Länge), wird das als Fehler „Datentyp … nicht lesbar“ angezeigt statt als Text `b'\x00…'` in die Datenbank geschrieben. Unbekannte Adressen nennen die passende Groß-/Kleinschreibung („gemeint ist vermutlich …“).
- **Unbekannte Adressen werden nicht mehr ungeprüft angelegt** (mittel). MCP `add_variables` prüft Adressen vorher am Gerät (bisher S7CommPlus) und überspringt unbekannte mit Grund; ist das Gerät nicht erreichbar, wird angelegt und gewarnt (`check_addresses=false` schaltet ab). In der Oberfläche fragt der Variablen-Dialog bei einer unbekannten Adresse „Trotzdem speichern?“. Neuer Endpunkt `POST /api/connections/{id}/check-addresses`.
- Bedingungen und Formeln mit Eingängen, die ein eigenes, längeres Abfrageintervall haben, galten fälschlich schnell als „veraltet“; jetzt zählt das Intervall der Variable.

### Neu
- **MCP:** `update_variables` (ein-/ausschalten, umbenennen, Einheit, Faktor, Offset, Intervall, Adresse; kein Löschen), `list_dashboards` und `save_dashboard` (gleiche Prüfung wie in der Oberfläche).
- **Formeln mit Zeitbezug** in berechneten Variablen (`formula`): `integral(x)` summiert x · Stunden (Trapez), z. B. `integral([Fronius/PAC]) / 1000` = kWh aus der Leistung ohne Zählerregister. `delta(x)` liefert die Änderung seit dem letzten Zyklus, `delta(x, 3600)` die Änderung über die letzten 3600 s (z. B. Verbrauch der letzten Stunde aus einem Zählerstand), `mean(x, 900)` den zeitgewichteten Mittelwert der letzten 900 s. Das Zeitfenster ist eine feste Zahl in Sekunden (1 s bis 31 Tage).
- Der Zustand (Summe, Verlauf) wird je Variable in der Konfigurations-DB gesichert (alle 60 s und beim Stoppen) und überlebt Neustarts und das Wiederherstellen einer Sicherung. Ändert man nur den Rest der Formel, läuft die Summe weiter; ändert sich das Argument von `integral()`, beginnt sie bei 0.
- Lücken: Neues Feld „Max. Lücke für integral/delta/mean (s)“ (Standard 300) an der Formel-Verbindung. Längere Pausen zwischen zwei Werten (Gerät offline, Wechselrichter nachts aus, Neustart) werden nicht überbrückt. Fehlt der Eingangswert, bleibt die Summe von `integral()` stehen, `mean()` rechnet mit den vorhandenen Werten im Fenster, `delta()` liefert keinen Wert.
- Hinweis: Zeitfunktionen sammeln nur Werte, wenn sie ausgewertet werden. In `if()` deshalb besser `integral(if(bedingung, x, 0))` statt `if(bedingung, integral(x), …)`. Für Tages-/Monatsverbrauch die Variable als Zähler markieren.
- **Abfrageintervall je Variable** (optional): Im Variablen-Dialog „Abfrageintervall (s)“, leer = wie Verbindung. So lassen sich an einer Verbindung z. B. Leistung jede Sekunde und Zählerstände nur stündlich lesen. Für eine Gruppe von Variablen über „gemeinsam bearbeiten“ (0 = zurück auf das Verbindungsintervall). Die Plugins bekommen je Zyklus nur die fälligen Variablen; Variablen mit gleicher Fälligkeit werden gemeinsam in einer Abfrage gelesen. Nach einer Verzögerung (langsames Gerät, Neuverbindung) wird nicht nachgeholt, sondern im Raster weitergezählt. Fällt die Verbindung aus, werden die betroffenen Variablen nach dem Neuverbinden sofort wieder gelesen, nicht erst nach ihrem Intervall. Bereich 0,1 s bis 7 Tage.
- Das Intervall steht auch im CSV-Export/-Import (Spalte `intervall_s`; ältere CSV-Dateien ohne Spalte lassen es unverändert), im Konfigurations-Export und in eigenen Gerätevorlagen (`interval_s`). Die Variablenliste zeigt ein eigenes Intervall unter dem Namen an.
- REST: `interval_s` an Variablen (`POST/PUT /api/connections/{id}/variables`, `/api/variables/{id}`, `variables/bulk-update`). Wird es beim Ändern weggelassen, bleibt der gespeicherte Wert.
- **Bedingtes Aufzeichnen:** Neues Feld „Aufzeichnen nur wenn“ an Verbindung und Variable (auch in „Gemeinsam bearbeiten“, CSV-Spalte `bedingung` und Gerätevorlagen als `write.condition`). Die Bedingung nutzt die Formel-Syntax, z. B. `status == "printing"` für den Creality-Drucker oder `[Fronius/PAC] > 50`. Ist sie nicht erfüllt oder fehlt ein Wert, wird nicht in die Datenbank geschrieben; Live-Werte, Alarme, Zähler und Anomalie-Erkennung laufen weiter, die Variablenliste zeigt „nicht aufgezeichnet: …“. Die Bedingung der Variable ersetzt die der Verbindung (`1` = immer). Nach einer Pause wird der erste Wert sofort geschrieben, auch bei „nur bei Änderung“. Leer = immer aufzeichnen wie bisher (kein BREAKING).
- **Formeln:** Texte in Anführungszeichen für Vergleiche (`==`, `!=`) und die Funktionen `and(…)`, `or(…)`, `not(x)`.

### Geändert
- Neue Spalte `variables.interval_s` (Standard 0 = wie Verbindung), legt der Collector beim Start selbst an. Kein BREAKING: Bestehende Variablen verhalten sich genau wie bisher.
- Formeln: höchstens 8 Zeitfunktionen (`integral`/`delta`/`mean`) je Formel. Faktor und Offset müssen endliche Zahlen sein (±1e15).
- Gelöschte Variablen und Verbindungen nehmen ihren gesicherten Zähler- und Formelzustand mit.

### Sicherheit
- Prüfung zu v0.28.0: kein kritischer oder hoher Befund, `pip-audit` ohne Treffer. Behoben (niedrig): Adressprüfung je Verbindung nur einmal gleichzeitig (schont die Verbindungsressourcen der SPS), Länge der Adressen begrenzt, Fehlermeldungen von „Durchsuchen“ maskieren Zugangsdaten, MCP lehnt `NaN`/`Infinity` bei Faktor/Offset ab und protokolliert auch teilweise ausgeführte Änderungen, Begrenzung der Zeitfunktionen je Formel (Größe des gesicherten Zustands), robuste Migration bei beschädigten Variablen-Parametern.

### Dokumentation
- Wiki DE/EN: Abfrageintervall je Variable und „Aufzeichnen nur wenn“ (Schreiben und Puffer), Formel-Syntax mit Text, Logik und Zeitfunktionen, S7: Download in die SPS und neue Fehlermeldungen, MCP: neue Werkzeuge. README (EN/DE) ergänzt.

## [0.27.0] – 2026-12-15

Keine inkompatiblen Änderungen (kein BREAKING). Update wie gewohnt.

### Sicherheit
- **Creality-Verbindung gehärtet** (mittel, Prüfung zu v0.27.0): Die Schnittstelle des Druckers ist unverschlüsselt und ohne Anmeldung. Ein Gerät, das an der Adresse des Druckers antwortet, konnte mit immer neuen Feldern den Arbeitsspeicher des Collectors füllen (im Versuch 230 MB in 4 s, ohne Obergrenze). Jetzt begrenzt: höchstens 500 Felder, Feldnamen bis 100 Zeichen, Texte auf 2048 Zeichen gekürzt, Strukturen bis 8 KB, Telegramme bis 1 MB (bisher 4 MB). Tief verschachtelte Telegramme beenden den Empfang nicht mehr, `NaN`/`Infinity` werden nicht als Messwert übernommen. Die Verbindung geht immer direkt zum Drucker, nie über einen Proxy aus `HTTP_PROXY`/`HTTPS_PROXY`; das Feld „IP-Adresse“ nimmt nur noch Adresse oder Hostname an.
- Kein kritischer oder hoher Befund. `pip-audit` ohne Treffer.

### Dokumentation
- Wiki DE/EN (Seite Smart Home) und README (EN/DE): neue Verbindung Creality-3D-Drucker; `GERAETE.md` mit Teststand K2 Pro.

### Neu
- **Verbindung „Creality 3D-Drucker (K1/K2)“** (`creality`) für Drucker mit Creality OS, z. B. **K2 Pro**, K2 Plus, K1, K1 Max, Hi: liest über die lokale WebSocket-Schnittstelle (Port 9999, ohne Root und ohne Anmeldung) Düsen-, Bett- und Kammertemperatur samt Soll, Druckstatus (Code und Text `idle`/`printing`/`paused`/`completed`/`stopped`/`error`), Fortschritt, Restzeit, Druckdauer, Dateiname, Schicht, Lüfter, Fehlercode. „Suchen“ listet alle Werte, die der Drucker liefert. Hält eine Verbindung offen, antwortet auf den Herzschlag, fragt nach 10 s Stille den vollen Zustand ab und verbindet nach „Daten veraltet nach (s)“ (Standard 30) neu. Sendet nur Abfragen, steuert den Drucker nicht. Die Schnittstelle ist nicht offiziell dokumentiert; am echten **K2 Pro** (Display-Firmware 1.1.8.3) bestätigt, andere Modelle nur gegen eine Nachbildung geprüft.
- `websockets` steht jetzt ausdrücklich in `requirements.txt` (kam bisher nur über `uvicorn[standard]`).

## [0.26.1] – 2026-12-14

Keine inkompatiblen Änderungen (kein BREAKING). Nur Weboberfläche (CSS/JS), keine Sicherheitsbefunde.

### Dokumentation
- Wiki DE/EN, Seite Android-App: Hinweis, dass Token und QR-Code nur einmalig angezeigt werden.

### Behoben
- **Weboberfläche auf dem Handy und in der Android-App:** unter 760 px Breite einspaltig (Liste über den Details, Verlauf-Zeitbereich unter der Variablenliste), Reiter waagrecht wischbar, Tabellen scrollen innerhalb ihrer Karte, Formulare und Dialoge in voller Breite. Bisher wurde die Detailspalte rechts aus dem Bild geschoben.
- **API-Token und Kopplungs-QR-Code bleiben nicht mehr stehen:** neuer Knopf „Fertig, ausblenden“; automatisch ausgeblendet beim Reiterwechsel und sobald das Token zum ersten Mal benutzt wurde (z. B. App gekoppelt). Der QR-Code wird nicht mehr am Rand abgeschnitten, auf schmalen Bildschirmen steht er unter dem Adressfeld.

## [0.26.0] – 2026-12-14

Keine inkompatiblen Änderungen (kein BREAKING). Update wie gewohnt; die Android-App ist optional und kommt als APK am GitHub-Release.

### Dokumentation
- Wiki DE/EN: neue Seite **Android-App** (Installieren, Koppeln per QR, Widget, Alarme/ntfy, Debug- vs. signierte APK, Sicherheit); API (`/api/v1/alarms`, Betrachter-Tokens), Benutzer, Dashboard und Startseite ergänzt. README (EN/DE) nennen die App.

### Sicherheit
- **Android-App:** Kopplung per Link (`datacollector://pair…`) fragt jetzt immer mit der Zieladresse nach, auch ohne bestehende Kopplung. Bisher konnte eine Webseite oder App eine noch nicht gekoppelte App ohne Rückfrage mit einem fremden Server koppeln (mittel, Prüfung zu v0.26.0).
- **GitHub Action `android.yml`:** Build nur noch mit Leserechten und ohne gespeichertes Token; ein eigener Job „release“ hängt das APK an das Release. Signiert wird nur der Stand von `main`.
- **Gradle-Wrapper:** Prüfsumme der Gradle-Distribution festgelegt (`distributionSha256Sum`).
- Kein kritischer oder hoher Befund.

### Neu
- **Android-App** (`android/`, Kotlin, ohne Google-Dienste): Dashboard, Ansichten und Weboberfläche in der App (WebView, auch per `http://` im LAN), Kopplung per **QR-Code** aus der Weboberfläche oder von Hand, **Homescreen-Widget** mit 1–4 Kacheln eines Dashboards (Einheit, Zustand alt/Fehler, letzter Stand bei Ausfall), **Alarm-Benachrichtigungen** per Hintergrundabfrage (WorkManager, 15/30/60/180 min, nur mit Netz) inkl. Meldung „Server nicht erreichbar“ und Hinweis auf ntfy für Sofort-Push. Das Token liegt AES-GCM-verschlüsselt mit Schlüssel im Android Keystore, keine Sicherung. Oberfläche DE/EN. Nur im Emulator bzw. per CI gebaut, nicht auf echten Geräten getestet.
- GitHub Action `android.yml`: Unit-Tests, Lint, Debug- und Release-APK; mit Secrets `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD` signiert und als `Datencollector-Android.apk` (+ `.sha256`) an das Release `v<Version>` gehängt. Versionsnummer der App = `VERSION` aus `app/main.py`.
- Weboberfläche, Benutzer → API-Tokens: nach dem Anlegen zusätzlich **QR-Code zum Koppeln** (`datacollector://pair?url=…&token=…`), Adresse anpassbar, Warnung ohne HTTPS. Der QR-Code entsteht nur im Browser (qrcode-generator, MIT, `app/static/qrcode.js`).
- API-Tokens auch für **Betrachter** (gelten wie deren Sitzung nur für Dashboards und Ansichten, nicht für `/api/v1`).
- REST-API: **`GET /api/v1/alarms`** – offene Grenzwert-Alarme, Anomalien und Störungen (Verbindung, Datenbank, Puffer, Sicherung) mit stabilem Schlüssel und Beginn; Fehlertexte maskiert.
- Anmeldung der App-WebView: Token als Cookie `dc_app` (HttpOnly, nur für den gekoppelten Host). Für dieses Cookie gelten die Browser-Regeln (Änderungen nur mit `X-DC` und passendem Origin), Token-Umfang und Sperrliste wie beim Bearer-Token. `/api/me` liefert `app: true`, die Seiten blenden dann „Abmelden“ aus.

### Geändert
- Docker- und Windows-Build überspringen reine Änderungen unter `android/`.

## [0.25.1] – 2026-12-14

Keine inkompatiblen Änderungen (kein BREAKING). Sicherheits-Update: Update wie gewohnt; die neue Spalte `users.ad_login` legt der Collector beim Start selbst an, Passwort-Hashes werden bei der nächsten Anmeldung umgestellt. HTTP-Verbindungen: Header-Werte erscheinen maskiert; bei Adressänderung neu eingeben.

### Dokumentation
- Wiki DE/EN und README: Passwort-Hash, HSTS, maskierte Header, AD-Neuprüfung (Anmeldename, `pwdLastSet` = 0) geprüft und ergänzt.

### Sicherheit
- Regel-ID von Anomalie- und Grenzwert-Regeln wird auch beim Einspielen einer Konfiguration geprüft (nur Buchstaben/Ziffern, höchstens 16 Zeichen); eine ungültige ID wird neu vergeben. Bisher konnte eine präparierte Importdatei mit einer ID wie `../alarms/x` den Lösch- oder Reset-Klick eines Admins auf eine andere Regel umlenken (niedrig, Prüfung zu v0.25.0).
- Zwei ungenutzte Wheel-Dateien (ldap3, pyasn1) aus dem Repo entfernt; installiert wird weiterhin nur über requirements.txt.
- **Neuprüfung der Domänenbenutzer mit eigenem Benutzerfilter:** gesucht wird jetzt mit dem Namen der letzten Anmeldung (neue Spalte `users.ad_login`, wird beim Start angelegt), nicht mehr mit dem sAMAccountName. Bisher sperrte ein Filter auf ein anderes Attribut (z. B. `mail`) die Benutzer bei der ersten Neuprüfung fälschlich. Der Filter bleibt dabei voll wirksam; gewertet wird nur ein Treffer, dessen Kontoname zum Benutzer passt. Benutzer aus v0.25.0 bekommen den Anmeldenamen bei ihrer nächsten Anmeldung.
- **„Benutzer muss Kennwort ändern“** (`pwdLastSet` = 0, vom Domänen-Admin zurückgesetzt) beendet die Sitzungen des Benutzers bei der nächsten Neuprüfung; bisher erst, nachdem das Kennwort geändert war. API-Tokens bleiben wie bei einer Kennwortänderung gültig.
- Nach dem **Wiederherstellen einer Sicherung** läuft sofort eine Neuprüfung der Domänenbenutzer (die Sicherung bringt den alten Stand der Sperren mit).
- Ein gültiges API-Token eines gesperrten Benutzers zählt nicht mehr als Fehlversuch. Bisher konnte ein Skript mit so einem Token alle Token-Zugriffe von derselben Adresse für 5 min sperren (z. B. hinter einem Reverse-Proxy).
- **Passwort-Hash:** PBKDF2-HMAC-SHA256 mit 600.000 statt 240.000 Runden (OWASP-Empfehlung). Bestehende Hashes werden bei der nächsten erfolgreichen Anmeldung automatisch umgestellt. Hinweis: Skripte mit Basic-Anmeldung prüfen das Passwort bei jedem Aufruf und werden dadurch etwas langsamer – dafür besser ein API-Token verwenden.
- **HSTS:** bei Aufrufen über HTTPS (direkt oder über Reverse-Proxy mit `X-Forwarded-Proto: https`) sendet der Collector `Strict-Transport-Security: max-age=31536000`.
- **„Zusätzliche Header“** von HTTP-Verbindungen: die Werte werden in der Oberfläche und in `GET /api/connections` wie Passwörter als `********` angezeigt (Namen bleiben sichtbar). Unverändert zurückgeschickte Zeilen behalten den gespeicherten Wert; ändert sich die Adresse, müssen die Werte neu eingegeben werden. Beim Anlegen einer Verbindung werden maskierte Werte abgelehnt.

## [0.25.0] – 2026-12-14

Keine inkompatiblen Änderungen (kein BREAKING). Update wie gewohnt; neue Spalten legt der Collector beim Start selbst an. Domänenbenutzer: Dienstkonto eintragen, sonst keine Neuprüfung (siehe Sicherheit).

### Sicherheit (Prüfung vor dem Release)
- Kein kritischer, hoher oder neuer mittlerer Befund. Offen (niedrig): Regel-ID beim Import nicht auf Hex geprüft; ungenutzte ldap3/pyasn1-Wheels im Repo; AD-Neuprüfung per sAMAccountName bei eigenem Benutzerfilter.

### Dokumentation
- Wiki DE/EN und README: Anomalie-Erkennung (Notifications), Sitzungsdauer, Neuprüfung und Kulanzzeit für Domänenbenutzer (Benutzer, Sicherheit, REST-API).

### Neu
- **Anomalie-Erkennung** (Reiter „Benachrichtigung“, opt-in je Regel): der Collector lernt je Variable ein Tagesprofil (jeder Tag gleich, Werktag/Wochenende oder je Wochentag) und meldet ungewöhnliche Verläufe über die vorhandenen Kanäle (apprise, E-Mail …). Ohne ML-Bibliotheken: robuste Statistik je Zeitraster (Median und MAD der letzten 7–120 Lerntage, Standard 28), das Profil folgt so den Jahreszeiten.
- Zwei Arten: **Verlauf** (Mittelwert je 15/30/60 min, z. B. Verbrauch nachts zu hoch) und **Schaltspiele** (Einschaltvorgänge je 60/120/240 min mit Einschaltschwelle, z. B. Wärmepumpe taktet). Optional **Bezugsvariable**: gelernt wird Wert ÷ Bezug (z. B. PV-Leistung ÷ Einstrahlung oder String A ÷ String B), damit trübe Tage keinen Alarm auslösen; Raster mit Bezug unter „Bezug mindestens“ zählen nicht.
- Ohne Spam: Richtung (zu hoch/zu niedrig/beides), Empfindlichkeit (Vielfaches der Streuung), automatische oder feste Mindestabweichung, Meldung erst nach n auffälligen Rastern in Folge, Entwarnung erst unter 75 % der Schwelle, Erinnerung im Abstand der allgemeinen Einstellung, optionales Zeitfenster. Raster mit zu wenig Werten (Verbindung gestoppt, Lücke) zählen weder für die Meldung noch fürs Lernen. In der Lernphase meldet die Regel nichts; der Lernstand steht in der Liste.
- **Profil-Ansicht** je Regel: üblicher Wert und Bereich ohne Meldung je Raster, dazu die heutigen Raster (auffällige rot). **Aus Datenbank anlernen** (InfluxDB/SQL) ersetzt das Profil durch die letzten Lerntage aus dem Verlauf, die Regel ist danach sofort scharf; „Neu lernen“ verwirft das Profil. Ändern sich Variable, Art, Bezug, Schwelle, Raster oder Profil, wird automatisch neu gelernt.
- Gelerntes Profil und offene Meldungen überstehen Neustarts (settings `anomaly_state:<id>`), Regeln in settings `anomaly`. Export/Import der Konfiguration enthält die Regeln (Variablen über Namen). API (nur Admin): `POST /api/notify/anomalies`, `DELETE /api/notify/anomalies/{id}`, `GET …/{id}/profile`, `POST …/{id}/learn`, `POST …/{id}/reset`; `GET /api/notify` liefert `anomalies` und `anomaly_state`. Höchstens 50 Regeln. Tests in tests/test_anomaly.py.

### Sicherheit
- **Domänenbenutzer (AD/LDAP) verlieren den Zugang, sobald sie in der Domäne gesperrt werden** (offener mittlerer Befund aus der Prüfung zu v0.24.0). Bisher behielt ein deaktivierter oder aus der Gruppe entfernter Benutzer seine gleitende Sitzung und seine API-Tokens.
- **Absolute Sitzungsdauer** für Domänenbenutzer (neu „Sitzung höchstens“, Standard 12 h, 0 = nur gleitend wie bisher): danach neu anmelden, auch bei laufender Nutzung. Lokale Benutzer unverändert.
- **Regelmäßige Neuprüfung** mit dem Dienstkonto (neu „Neuprüfung alle“, Standard 15 min, 0 = aus) für jeden Domänenbenutzer mit Sitzung oder API-Token: Konto nicht mehr vorhanden, deaktiviert, abgelaufen (`accountExpires`) oder in keiner eingetragenen Gruppe mehr → Sitzungen enden, Tokens gelten nicht mehr (Benutzerliste zeigt „gesperrt (Domäne)“ mit Grund). Kommt das Konto zurück, gibt die nächste Prüfung oder Anmeldung den Zugang wieder frei, Tokens müssen nicht neu angelegt werden. Rolle aus den Gruppen geändert → wird sofort übernommen. Passwort in der Domäne nach Sitzungsbeginn geändert (`pwdLastSet`) → Sitzungen enden, Tokens bleiben.
- **Domäne nicht erreichbar:** nichts wird geändert, Sitzungen und Tokens gelten noch die Kulanzzeit lang (neu „Kulanzzeit bei Ausfall“, Standard 24 h ab der letzten erfolgreichen Prüfung), danach werden sie gesperrt, bis die Domäne wieder antwortet. Lokale Benutzer und der Notfall-Admin (`WEBUI_PASSWORD`) sind nie betroffen.
- Ohne Dienstkonto ist keine Neuprüfung möglich (der Collector kennt das Benutzerpasswort nicht); die Karte weist darauf hin, die absolute Sitzungsdauer gilt trotzdem. Domänen-Anmeldung abgeschaltet → Sitzungen und Tokens von Domänenbenutzern gelten nicht mehr.
- Anmeldung lehnt jetzt auch abgelaufene Domänenkonten ab (`accountExpires`).
- Protokoll: Sperren, Freigeben, Rollenwechsel, beendete Sitzungen, Ausfall und Wiederkehr der Domäne stehen im Änderungsprotokoll (Benutzer „Domäne“), Ausfall nur einmal je Störung.
- Karte „Anmeldung mit Domänenkonto“: Stand der letzten Prüfung, gesperrte Benutzer, Knopf „Jetzt prüfen“. API: neue Felder `session_max_h`, `recheck_min`, `offline_grace_h` und `recheck_state` (nur lesen) in `GET/PUT /api/auth/ldap`, neu `POST /api/auth/ldap/recheck` (nur Admin, nicht mit API-Token). `GET /api/users` liefert zusätzlich `ad_block` und `ad_checked`.
- Datenbank: neue Spalten `users.ad_checked`, `users.ad_block`, `sessions.created` (werden beim Start angelegt). Bestehende Sitzungen bekommen als Beginn ihren letzten Verlängerungszeitpunkt, die Kulanzzeit bestehender Domänenbenutzer beginnt mit dem Update. Kein BREAKING. Tests in tests/test_adcheck.py (ldap3-Mock).

## [0.24.0] – 2026-12-14

Keine inkompatiblen Änderungen (kein BREAKING). Update wie gewohnt; neue Tabellen/Spalten legt der Collector beim Start bzw. beim ersten Schreiben selbst an. **Grafana-Dashboards neu importieren** (InfluxDB-Fehler behoben, Einheit im Namen).

### Dokumentation
- Wiki DE/EN: neue Seiten BACnet/IP, EtherNet/IP, Dashboard und App, Verbrauchsberichte, Aufbewahrung und Verdichtung, Health-Check und Prometheus, REST-API und Tokens, KI-Assistenten (MCP) mit Einrichtung für Claude Code und Claude Desktop. Ergänzt: zusätzliches Sicherungsziel, eigene Gerätevorlagen, Einheit je Variable (auch SQL-Spalte `einheit`/Influx-Tag `unit`), Variablenliste im Verlauf, Grafana neu importieren, Umgebungsvariablen `BACKUP_PASSPHRASE`, `MONITORING_TOKEN`, `HEALTHCHECK_STRICT`, Rechte von API-Tokens. README DE/EN entsprechend.
- Unraid-Vorlage: neue Felder *Backup passphrase*, *Monitoring token* und *Strict health check* (erweiterte Ansicht), Beschreibung um die neuen Funktionen ergänzt. docker-compose.yml: neue Variablen als Kommentar, Beispielpasswort durch Platzhalter ersetzt.

### Hinzugefügt
- Weboberfläche zeigt das Datencollector-Symbol als Favicon im Browser-Tab (auch auf Anmelde- und Einrichtungsseite) und als Home-Bildschirm-Symbol auf iOS/Android.

### Neu
- **MCP-Server** unter `/mcp` (Model Context Protocol, Streamable HTTP, zustandslos mit JSON-Antworten): KI-Assistenten wie Claude Desktop/Claude Code fragen den Collector direkt, z. B. „Wie viel hat die PV letzte Woche erzeugt?“. Kein eigener Container, läuft im selben Prozess (Docker und EXE). Anmeldung mit API-Token (`Authorization: Bearer dct_…`), Rechte wie bei `/api/v1`: Admin und Bearbeiter, Betrachter haben keinen Zugriff.
- Lese-Werkzeuge: `info`, `list_connections`, `get_connection` (Passwörter/Tokens maskiert), `list_variables`, `get_current_values`, `get_history` (Punkte plus Min/Max/Mittel/erster/letzter Wert, höchstens 10 Variablen und 1000 Punkte), `get_consumption` (Verbrauch je Stunde/Tag/Woche/Monat/Jahr mit Summe), `list_databases`, `get_alarms`, `get_diagnostics`, `list_connection_types`.
- Konfig-Werkzeuge nur mit **Schreib-Token** oder Basic-Anmeldung (mit Lese-Token unsichtbar): `create_connection` (standardmäßig gestoppt), `update_connection` (nur angegebene Felder; gespeicherte Passwörter bleiben, Adresswechsel verlangt das Passwort neu), `test_connection`, `browse_connection`, `add_variables` (bis 200, vorhandene Namen werden übersprungen). SQL-Abfragen als Quelle weiterhin nur Admin. Jede Änderung steht mit Token-Namen im Änderungsprotokoll („MCP: …“). Bewusst **kein Löschen** und **kein Schreiben von Werten auf Geräte**.
- Grenzen: 120 Aufrufe je Token und Minute (danach 429), Anfrage max. 512 KB, Antwort max. 120.000 Zeichen (sonst Hinweis zum Eingrenzen), Fehlermeldungen ohne Zugangsdaten. Aus dem Internet nur über HTTPS/Reverse-Proxy erreichbar machen.
- Neue Abhängigkeit `mcp` 2.3 (offizielle MCP-Python-SDK, MIT) mit Unterpaketen, siehe THIRD_PARTY.md. Der EXE-Selbsttest ruft `/mcp` auf. Tests in tests/test_mcp.py.
- **Dashboard** (neue Seite `/dashboard`, Reiter „Dashboard“ in Einstellungen und Verlauf): frei anordenbare Kacheln je Dashboard, mehrere Dashboards. Kacheltypen **Wert** (groß mit Einheit und Zeitstempel), **Anzeige** (Halbkreis-Gauge mit Min/Max) und **Verlaufslinie** (Sparkline über 15 min bis 7 Tage aus der gewählten Datenbank). Je Kachel Titel, Breite 1–4, Höhe 1–3, Nachkommastellen und Warngrenzen unter/über (Kachel wird farbig markiert, bei Anzeige und Verlaufslinie auch als Marke bzw. Fläche). Werte kommen alle 5 s direkt von den Verbindungen (ohne Datenbank), Verlaufslinien jede Minute; im Hintergrund-Tab wird nicht abgefragt. Zustand je Kachel: veraltet (älter als 3 Leseintervalle, mind. 60 s), Fehler, Verbindung gestoppt, Variable nicht gefunden.
- Anordnen: im Bearbeiten-Modus Kacheln mit der Maus verschieben oder mit ◀ ▶ (Handy). Raster passt die Spaltenzahl an die Breite an (Handy 2 Spalten).
- Rechte: Admin und Bearbeiter legen Dashboards an und ändern sie; Betrachter sehen Dashboards mit „Für Betrachter sichtbar“ (Standard an). Kacheln verweisen über Verbindungs- und Variablennamen; Export/Import der Konfiguration enthält die Dashboards.
- **Als App installierbar (PWA)**: Web-App-Manifest (`/manifest.webmanifest`, Start auf `/dashboard`), Symbole 192/512 px und Service Worker (`/sw.js`), der nur die Oberfläche zwischenspeichert, nie Messwerte oder `/api`. Installieren klappt nur über HTTPS (`HTTPS=1` oder Reverse-Proxy) oder `localhost`; über `http://<IP>` bieten Browser nur eine Verknüpfung an.
- API: `GET /api/dashboards`, `POST /api/dashboards` (anlegen/ändern, `{id, name, shared, target, tiles}`), `DELETE /api/dashboards/{id}`, `GET /api/dashboards/{id}/live`, `POST /api/dashboards/{id}/spark`. Höchstens 50 Dashboards mit je 60 Kacheln. Tests in tests/test_dashboard.py.
- **REST-API mit API-Tokens und OpenAPI-Doku** für Skripte, n8n, Node-RED, Home Assistant: stabile, nur lesende Endpunkte unter `/api/v1` – `info`, `connections`, `variables`, `values` (aktuelle Werte mit Einheit und Zeitstempel, filterbar nach Verbindung/Variable), `values/{id}`, `targets` (ohne Zugangsdaten), `history` (Verlauf aus InfluxDB/SQL, Mittel je Raster) und `consumption` (Verbrauch je Stunde/Tag/Woche/Monat/Jahr aus Zählerständen). Zeiten als Unix-Sekunden/-Millisekunden, ISO 8601, `now` oder relativ (`-24h`, `-7d`). Felder in v1 werden nur ergänzt, nie umbenannt.
- **API-Tokens** (Reiter „Benutzer“, nur Admin): je Benutzer, Umfang „nur lesen“ oder „lesen und ändern“, Ablauf 30/90/365 Tage oder unbegrenzt, jederzeit widerrufbar, zuletzt benutzt mit IP. Ein Token hat höchstens die Rechte seines Benutzers (gesperrter oder gelöschter Benutzer = Token sofort ungültig; Betrachter haben keinen API-Zugriff). Gespeichert wird nur der SHA-256, das Token (`dct_…`, 256 bit) wird nur einmal angezeigt. Anfrage mit `Authorization: Bearer dct_…`, gilt auch für die bisherige API (`/api/…`) und für `/health?details=1` und `/metrics` (Admin/Bearbeiter). Mit Token gesperrt: Tokens und Benutzer verwalten, Domänen-Anmeldung, eigenes Passwort. Änderungen per Token stehen mit Token-Namen im Änderungsprotokoll. 20 falsche Tokens sperren die IP für 5 min. Beim Wiederherstellen einer Sicherung bleiben inzwischen widerrufene Tokens ungültig.
- **OpenAPI-Doku** unter `/api-docs` (Swagger UI, lokal ausgeliefert, nur angemeldet; `/docs` leitet dorthin um), Schema unter `/api/v1/openapi.json` mit Beispielen für curl und n8n. Basic-Auth für Skripte bleibt unverändert.
- API: `GET /api/tokens`, `POST /api/tokens` (`{name, user_id, scope: read|write, days|null}` → Token im Klartext nur in dieser Antwort), `DELETE /api/tokens/{id}`. Nur Admin. Neue Tabelle `api_tokens` (wird automatisch angelegt). Tests in tests/test_api_v1.py.
- Swagger UI 5.36 (Apache-2.0) liegt unter `app/static/swagger/`, siehe THIRD_PARTY.md.
- **Eigene Gerätevorlagen** (Export/Import): Bei jeder Verbindung speichert „Als Vorlage speichern …“ die Variablen (alle oder nur die ausgewählten) mit Adresse, Datentyp, Byte-Reihenfolge, Faktor, Offset, Einheit, Zähler- und Schreibeinstellungen als Vorlage – ohne IP, Benutzer, Passwörter, Tags oder Measurement. „Gerätevorlagen“ unter der Verbindungsliste zeigt alle eigenen Vorlagen mit Export (JSON), Umbenennen, Löschen und Import; eingebaute Modbus-Vorlagen lassen sich als Ausgangspunkt exportieren. Eigene Modbus-Vorlagen erscheinen in der Auswahl „Gerätevorlage“ als „Eigene: …“ (Variablen suchen wie bei den eingebauten); für alle anderen Typen (außer SQL-Abfragen als Quelle) gibt es beim Anlegen „Variablen aus eigener Gerätevorlage“ und bei bestehenden Verbindungen „Aus Vorlage …“. Modbus TCP und RTU teilen sich die Vorlagen.
- Modbus-Adressen stehen in der Vorlage 0-basiert und werden beim Speichern und Anwenden an die Adressierung der Verbindung angepasst; „wie Verbindung“ bei der Byte-Reihenfolge wird beim Speichern durch die Einstellung der Verbindung ersetzt.
- Import sicher: höchstens 1 MB, nur JSON (keine Code-Ausführung), Feld `format: "datacollector-template"`, jeder Parameter wird gegen das Variablen-Schema des Verbindungstyps geprüft (Auswahlwerte, Zahlen, Modbus-Adressen 0–65535, Einheit, Zähler, Schreibmodus) und die Plugin-Prüfung (z. B. Formeln) läuft mit. Passwort-Felder und unbekannte Parameter werden verworfen und gemeldet. Höchstens 2000 Variablen je Vorlage, 200 Vorlagen.
- API: `GET /api/device-templates`, `POST /api/connections/{id}/device-template` (`{name, description, ids?}`), `POST /api/device-templates/import` (JSON im Body), `GET /api/device-templates/{id}/export`, `GET /api/device-templates/builtin/export?name=…`, `PUT`/`DELETE /api/device-templates/{id}`, `GET /api/connections/{id}/device-templates/{tid}/items`. Admin und Bearbeiter; Änderungen stehen im Änderungsprotokoll. Gespeichert in den Einstellungen (`device_templates`), damit auch in Konfig-Sicherungen enthalten. Tests in tests/test_devtemplates.py.
- **Aufbewahrung und Verdichtung** je Datenbank (opt-in, standardmäßig aus): Rohwerte bleiben N Tage (Standard 30), danach werden sie zu Mittelwerten je 1/5/15 min oder 1 h zusammengefasst, optional ab M Tagen zu Stundenmitteln (Standard 365), und auf Wunsch nach K Tagen gelöscht (Standard 0 = nie). Zähler-Variablen bekommen den Höchstwert statt des Mittelwerts, damit Verbrauchsbalken stimmen. Die verdichteten Werte landen in derselben Tabelle bzw. InfluxDB-Serie mit dem Zeitstempel am Intervallanfang, daher funktionieren Verlauf, Ansichten und Grafana-Dashboards ohne Änderung. InfluxDB: Ganzzahl-Felder bleiben Ganzzahl, Bool/Text = letzter Wert je Intervall. SQL Zeilenformat: Textzeilen bleiben unverändert, Bool (1/0) wird zum Anteil. SQL Spaltenformat: Textspalten = ein Wert je Intervall.
- Sicher: läuft erst, nachdem ein Admin die **Vorschau** (ältester Wert, betroffene Werte je Stufe) gesehen und **bestätigt** hat; jede Änderung an Tagen/Intervall oder am Ort der Daten (Server, Datenbank, Bucket, Tabelle, Format) braucht eine neue Bestätigung. SQL: Lesen, Löschen und Einfügen eines 6-h-Abschnitts in einer Transaktion. InfluxDB: verdichtete Werte werden vor dem Löschen als Journal auf die Platte geschrieben und nach einem Absturz nachgeschrieben; gelöscht wird nur je Measurement und `connection`-Tag (Daten anderer Programme im selben Bucket bleiben). Läuft stündlich im Hintergrund, höchstens 10 min am Stück, wöchentlich wird alles erneut geprüft (z. B. spät nachgeschriebener Puffer). Fehler erscheinen beim Ziel und werden über die Benachrichtigung gemeldet.
- API: `GET /api/targets/{id}/retention`, `POST /api/targets/{id}/retention/preview`, `POST /api/targets/{id}/retention/confirm` (`{"fingerprint"}` aus der Vorschau), `POST /api/targets/{id}/retention/run`. Ändern nur Admin; Bestätigen und Starten stehen im Änderungsprotokoll. Tests in tests/test_retention.py (gegen echte InfluxDB/PostgreSQL/MariaDB/MSSQL, wenn `DC_TEST_*` gesetzt). InfluxDB-Token braucht Schreibrecht (Löschen gehört dazu).
- Verdichtung behält im SQL-Zeilenformat die Spalte `einheit` (Einheit je Variable).
- **Verbrauchsberichte** (neuer Reiter „Berichte“): Tages-, Wochen-, Monats- oder Jahresbericht aus einer Datenbank mit Verlauf (InfluxDB oder SQL) als **PDF** und/oder **CSV**. Zähler-Variablen zeigen den Verbrauch je Stunde/Tag/Monat aus dem bereinigten Zählerstand (wie Verlauf → Verbrauch) mit Summe und Zählerstand am Anfang/Ende, andere Variablen Ø (Mittel der Stundenmittel), Min und Max. PDF mit Zusammenfassung, Balkendiagramm je Zähler und Tabelle; CSV mit Semikolon und Dezimalkomma (Englisch: Komma und Punkt), UTF-8 mit BOM für Excel. Zeitgrenzen in Ortszeit, auch bei Zeitumstellung (23/25 Stunden). Höchstens 12 Variablen je Bericht, 50 Berichte.
- Herunterladen für den letzten abgeschlossenen, den laufenden oder einen frei gewählten Zeitraum (Admin und Bearbeiter); Vorschau aus dem Dialog, auch ungespeichert.
- **Zeitgesteuert senden** (nur Admin): nach Ende des Zeitraums zur eingestellten Stunde (täglich, montags, am 1. des Monats bzw. am 1. Januar) an alle oder ausgewählte Benachrichtigungskanäle. E-Mail, Telegram, ntfy, Pushover und Discord bekommen PDF/CSV als Anhang, andere Kanäle nur die Zusammenfassung im Text. Sprache wählbar (Standard: Sprache der Meldungen). Neu angelegte oder geänderte Zeitpläne senden keine alten Zeiträume nach. Fehlschläge (z. B. Datenbank nicht erreichbar) werden nach 15 min, 1 h und dann alle 6 h wiederholt, bis der nächste Zeitraum fällig ist; Fehler stehen in der Liste und im Protokoll. Knopf „Senden“ schickt sofort.
- API: `GET /api/reports`, `POST /api/reports`, `DELETE /api/reports/{id}`, `POST /api/reports/render` (`{id | report, date, kind, format, lang}` → Datei), `POST /api/reports/{id}/send`. Anlegen, Ändern, Löschen und Senden nur Admin; Herunterladen auch Bearbeiter. Export/Import der Konfiguration enthält die Berichte (Variablen über Verbindungs- und Variablennamen zugeordnet). Tests in tests/test_report.py.
- Neue Abhängigkeit `fpdf2` (LGPL-3.0, reines Python) für PDF; Schrift DejaVu Sans Condensed liegt bei (`app/fonts/`, Bitstream-Vera-Lizenz), damit Umlaute und alle 8 Sprachen im PDF stimmen. Der EXE-Selbsttest erzeugt ein Test-PDF.
- Benachrichtigungen können Dateien anhängen (`notify.send(..., attach=[…])`).
- **Zusätzliches Sicherungsziel** (Reiter „Sicherung“, nur Admin): kopiert die Konfig-Sicherungen nach jeder Sicherung zusätzlich auf eine **SMB-Freigabe** (Windows, NAS; optional SMB-3-Verschlüsselung erzwingen), einen **S3-kompatiblen Speicher** (AWS, MinIO, Backblaze B2, Wasabi …) oder **WebDAV** (Nextcloud, ownCloud, NAS). Abgleich statt Einzelkopie: was am Ziel fehlt, wird nachgeholt (auch nach dem Start und nach Ausfällen); hochgeladene Sicherungen werden nicht übertragen. Am Ziel bleiben die letzten N automatischen Sicherungen (Standard 30), manuelle bleiben, bis man sie dort löscht.
- Optionale **Verschlüsselung** vor dem Hochladen als AES-256-Zip (`*.db.zip`, mit 7-Zip zu öffnen), standardmäßig an. Passphrase mindestens 12 Zeichen, aus der Oberfläche oder der Umgebungsvariable `BACKUP_PASSPHRASE` (hat Vorrang); sie wird nie protokolliert und nie an die Oberfläche zurückgegeben. Verschlüsselte Sicherungen lassen sich über „Sicherung hochladen“ wieder einspielen (Passphrase wird abgefragt, leer = gespeicherte).
- Knöpfe „Ziel testen“ (Ordner anlegen, Testdatei schreiben, auflisten, löschen, mit den Werten aus dem Formular) und „Jetzt übertragen“. Zeitüberschreitung 10 s Verbindungsaufbau / 30 s je Anfrage, Wiederholung nach 1, 5 und 15 min, dann stündlich. Fehler erscheinen in der Überwachung und werden über die Benachrichtigungskanäle gemeldet; Passwörter, Schlüssel und Passphrase werden aus Fehlermeldungen entfernt. Gespeicherte Passwörter bleiben maskiert und werden bei geänderter Adresse nicht wiederverwendet.
- API: `GET/PUT /api/backups/remote`, `POST /api/backups/remote/test`, `POST /api/backups/remote/sync`; `POST /api/backups/upload` nimmt auch `.db.zip` an (Passphrase optional im Header `X-Backup-Passphrase`). Nur Admin. Tests in tests/test_remote_backup.py (WebDAV-Test mit wsgidav, falls installiert).
- Neue Abhängigkeiten: `smbprotocol` (MIT) und `minio` (Apache-2.0), siehe THIRD_PARTY.md. WebDAV nutzt das vorhandene `requests`.
- **BACnet/IP** (neuer Verbindungstyp, Bibliothek BACpypes3): liest `present-value` oder andere Eigenschaften (z. B. `status-flags`, `priority-array` mit Index) von Objekten wie `analog-input,1`, kurz auch `AI1`, `AV:3`, `MSV7`. Mehrere Werte gebündelt per ReadPropertyMultiple; lehnt das Gerät das ab, wird automatisch einzeln gelesen. Geräte-Instanz wird bei Bedarf per Who-Is an die IP ermittelt (Unicast, klappt auch im Docker-Bridge-Netz). Geräte hinter einem BACnet-Router (MS/TP) über `Netz:MAC`. Variablen suchen liest die Objektliste (auch ohne Segmentierung) mit Name, Beschreibung und Einheit. Eigener UDP-Port standardmäßig automatisch, damit mehrere BACnet-Verbindungen gleichzeitig laufen. Timeout je Anfrage einstellbar, antwortet das Gerät nicht, baut der Collector die Verbindung mit wachsender Pause neu auf. Teststand 🧪.
- **EtherNet/IP (CIP)** (neuer Verbindungstyp, Bibliothek pycomm3): Allen-Bradley ControlLogix/CompactLogix/Micro800 mit symbolischen Tags inkl. Strukturen, Arrays und Programm-Tags, Tag-Liste durchsuchen (Teststand 📄); Omron NJ/NX über veröffentlichte Netzwerkvariablen (Read Tag, Datentyp aus der Antwort) und CIP-Objekt-Attribute beliebiger EtherNet/IP-Geräte als `@Klasse/Instanz/Attribut` (Teststand 🧪, gegen Nachbildung). Slot bzw. CIP-Route für ControlLogix-Racks. Verbindungsabbruch führt zu Neuverbindung, falsche Tags nur zu einem Fehler an der Variable.
- Beide Typen im Verbindungstest (UDP bzw. TCP 44818) und im Selbsttest der Windows-EXE. Tests: tests/test_bacnet.py, tests/test_enip.py. Neue Abhängigkeiten `bacpypes3` (MIT) und `pycomm3` (MIT), siehe THIRD_PARTY.md.
- **Health-Endpunkt und Prometheus-Metriken** für Docker/Unraid, Uptime Kuma, Prometheus/Grafana Agent. `GET /health` liefert den Gesamtzustand `ok`, `degraded` oder `fail` (HTTP 503 bei `fail`) und bleibt ohne Anmeldung erreichbar. Bewertung: laufende Verbindung mit Verbindungs-/Lesefehler bzw. aktive Datenbank mit Schreibfehler = `fail` für diesen Teil; Variablen mit Fehler, Puffer ab 80 % oder weniger als 200 MB frei = `degraded`; gesamt `fail`, wenn alle aktiven Datenbanken oder alle laufenden Verbindungen ausgefallen sind. Gestoppte Verbindungen und deaktivierte Datenbanken zählen nicht.
- `GET /health?details=1` (Zustand je Verbindung und Datenbank) und `GET /metrics` (Prometheus-Textformat: Zustand, Lesedauer letzte/Ø/max, Zyklen, Neuverbindungen, Variablen mit Fehler, geschrieben/verworfen, Puffer, Schreib- und Eingangsrate, letztes Schreiben, Laufzeit, freier Speicher). Zugriff nur mit Token (`Authorization: Bearer …`), für angemeldete Admins/Bearbeiter oder, wenn eingestellt, offen. Antworten enthalten nur Namen, Typ und Zustand, keine Adressen, Fehlertexte oder Zugangsdaten. Falsche Tokens sperren die IP nach 5 Versuchen für 5 min.
- Einstellung im Reiter „Diagnose“ (nur Admin): Zugriff „Nur mit Token“ (Standard) oder „Offen“, Token erzeugen (wird nur einmal angezeigt, gespeichert wird nur der Hash) und löschen, Beispiele für Prometheus und Uptime Kuma. Alternativ Token per Umgebungsvariable `MONITORING_TOKEN`. API: `GET/PUT /api/monitoring`, `POST/DELETE /api/monitoring/token` (nur Admin). Tests in tests/test_health.py.
- **Einheit je Variable** (W, kWh, °C …): neues Feld „Einheit“ im Variablen-Dialog (mit Vorschlägen), in der Massenänderung („-“ = leeren) und als Spalte `einheit` im CSV-Export/-Import (fehlt die Spalte, bleibt die Einheit unverändert). Angezeigt in der Variablenliste, im Verlauf (Y-Achse, Legende, Tooltip), auf der Betrachter-Seite, in der Diagnose und bei Grenzwert-Alarmen (Liste und Meldungstext, z. B. „PAC = 12 W (Bedingung: < 50 W)“).
- Beim Übernehmen aus „Variablen suchen“ wird die Einheit vorbelegt, wo sie bekannt ist: Modbus-Gerätevorlagen und andere Bezeichnungen mit „[W]“, KNX nach Datenpunkttyp (auch ETS-Import), Home Assistant (`unit_of_measurement`), SML/D0-Zähler aus dem Telegramm.
- Ziele: **SQL** (Format „Zeilen“) schreibt die Einheit in die neue Spalte `einheit` (VARCHAR(16), NULL). Neue Tabellen bekommen sie sofort, bestehende per `ALTER TABLE … ADD` beim ersten Schreiben; fehlt dafür das Recht, wird ohne Einheit weitergeschrieben (Warnung im Protokoll). Format „Spalten“ speichert keine Einheit. **InfluxDB**: neue Option „Einheit als Tag „unit“ schreiben“, standardmäßig aus, weil ein zusätzlicher Tag für bestehende Reihen eine neue Serie anlegt.
- Grafana-Vorlagen zeigen die Einheit im Namen („Verbindung · Variable W“): Flux über den Tag `unit` (fehlt er, bleibt der Name wie bisher), SQL über die Spalte `einheit`. Getestet mit Grafana 11.6, InfluxDB 2.7, PostgreSQL 16. Wer die SQL-Dashboards neu importiert, braucht die Spalte `einheit` (legt der Collector selbst an).
- API: Variablen haben das Feld `unit` (max. 16 Zeichen, ohne `<>&"'[]{}\`); Massenänderung `set.unit`; `/api/history/series` und `/api/views/{id}/history` liefern die Einheit mit. Datensätze an Ziele tragen optional `unit`.

### Geändert
- Docker-`HEALTHCHECK` bleibt ein Lebenszeichen: Der Container gilt als gesund, solange die Weboberfläche antwortet, auch bei `fail` (ein Neustart hilft z. B. bei nicht erreichbarer Datenbank nicht). Mit `HEALTHCHECK_STRICT=1` wird `fail` als ungesund gemeldet. `/health` liefert zusätzlich zum bisherigen `ok` das Feld `status`; `ok` ist jetzt `false` bei `fail`.
- Verlauf: Die Variablenliste links zeigt lange Namen vollständig (Umbruch an `_` und `.`, voller Name als Tooltip). Variablen mit gemeinsamem Präfix (Teil vor dem letzten Punkt, z. B. DB-Name) stehen unter einer Zwischenüberschrift und werden nur mit dem Rest angezeigt. Die Seitenleiste lässt sich an der unteren rechten Ecke breiter ziehen, die Breite wird im Browser gemerkt.
- **Zähler-Einheit vereinheitlicht**: Die Einheit steht jetzt an der Variable, der Zähler übernimmt sie (eigenes Feld im Zähler-Abschnitt entfällt). Beim ersten Start wird die bisherige Zähler-Einheit automatisch als Einheit der Variable übernommen; ältere Exporte und Skripte, die die Einheit nur unter `meter.unit` senden, funktionieren weiter. Kein BREAKING.
- Verlauf: Die Breite der Y-Achse richtet sich nach der längsten Beschriftung, lange Zahlen werden nicht mehr abgeschnitten.
- Verlauf: Verbindungen und Präfix-Gruppen in der Variablenliste lassen sich auf- und zuklappen (mit Anzahl und Farbmarken der gewählten Variablen im Kopf), dazu „Alle aufklappen“/„Alle zuklappen“. Der Zustand wird im Browser gemerkt; beim Filtern ist alles aufgeklappt.
- CI: Die Beschreibung des GitHub-Releases kommt jetzt aus `.github/release-notes/v<Version>.md` (falls vorhanden) bzw. aus dem Abschnitt der Version in `CHANGELOG.md` (`tools/release_notes.py`). Bisher setzte jeder Push auf main sie auf den reinen Download-Hinweis zurück. Notes für 0.23.0 nachgetragen.

### Behoben
- Grafana-Dashboard InfluxDB: Die Auswahl „Verbindung“ brach mit `panic: runtime error: index out of range [0] with length 0` ab, sobald im Bucket ein Measurement ohne Tag `connection` lag (z. B. Daten anderer Programme). Ursache ist ein Fehler in InfluxDB 2.7 bei `schema.tagValues` mit `contains()` über mehrere Measurements, nicht die Grafana-Version. Die Abfrage prüft jetzt zuerst `exists r.connection`. Dashboards unter `grafana/` neu importieren.
- Grafana-Dashboard InfluxDB: „Verbrauch je Tag“ lief unter Grafana 10.4 auf einen Flux-Fehler (`undefined identifier`), weil 10.4 einen einzelnen Zähler bei `:json` ohne Anführungszeichen einsetzt. Getestet mit Grafana 10.4, 11.6 und 13.0.

### Sicherheit
- Sicherheitsprüfung vor v0.24.0 (AuthN/AuthZ aller Endpunkte, Injection, SSRF, Geheimnisse, Uploads, Limits, Abhängigkeiten, Docker, EXE). Abhängigkeiten mit pip-audit geprüft: keine bekannten Schwachstellen. Kein kritischer Befund; behoben:
- **API-Tokens kommen nicht mehr an Sicherungen** (hoch): Mit dem Token eines Admins ließ sich eine Konfig-Sicherung herunterladen – auch mit Umfang „nur lesen“. Die Sicherung enthält alle Passwörter der Verbindungen und Datenbanken sowie die Passwort-Hashes. Mit Schreib-Token waren zudem Hochladen und Wiederherstellen möglich (ersetzt die Benutzer). Mit Token jetzt gesperrt: Sicherung herunterladen, hochladen, wiederherstellen, löschen, Sicherungs-Einstellungen und zusätzliches Sicherungsziel ändern/testen/abgleichen. Erlaubt bleiben Liste, Stand des zusätzlichen Ziels und „Jetzt sichern“. Sitzung (Oberfläche) und Basic-Auth sind unverändert. API-Tokens gibt es erst seit dieser Version, daher nicht BREAKING.
- **Lese-Tokens lösen keine Tests mehr aus** (mittel): Verbindungstest/Diagnose (auch mit frei wählbarer Adresse), Durchsuchen, Datenbank-Test (legt Testpunkt bzw. Tabelle an), Test-Benachrichtigung und ETS-Import brauchen jetzt ein Schreib-Token – wie schon die MCP-Werkzeuge. Mit Lese-Token gehen an POSTs nur noch Verlauf, Verbrauch, Ansichten, Dashboard-Verlaufslinien, Bericht erzeugen, Verdichtungs-Vorschau und `/mcp`.
- **Größe von Anfragen begrenzt** (mittel): Anmeldung und Ersteinrichtung (ohne Anmeldung erreichbar) nehmen höchstens 64 KB an und verlangen `Content-Length` (sonst 411/413); alle übrigen Aufrufe höchstens 70 MB. Vorher konnte eine riesige Anfrage an `/api/login` den Arbeitsspeicher füllen.
- MCP `get_connection` zeigt bei „Zusätzliche Header“ (HTTP/REST) nur noch die Namen, die Werte als `********` (dort stehen oft API-Schlüssel) (niedrig).
- InfluxDB-Verlauf: `${` in Variablen-, Verbindungs- und Measurement-Namen wird in der Flux-Abfrage entschärft; vorher wertete Flux `${…}` als Ausdruck aus und solche Variablen blieben im Verlauf leer (niedrig).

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
