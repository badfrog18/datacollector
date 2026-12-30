# Datenbanken

Reiter **Datenbanken → + Neue Datenbank**. Es können beliebig viele Datenbanken angelegt werden; pro Verbindung wird unter *Schreiben nach* gewählt, wohin geschrieben wird (nichts angehakt = alle aktiven). Jede Datenbank hat ihren eigenen Schreib-Thread und [Puffer](writing.md#puffer-bei-datenbank-ausfall) – fällt eine aus, laufen die anderen weiter.

## Interne Datenbank (SQLite)

Der Einstieg ohne eigenen Datenbankserver: Die Messwerte liegen in einer Datei im Datenordner (Standard `messwerte.db` neben `collector.db`, in Docker im Volume `/data`). Verlauf, Verbrauch, Dashboard, Berichte, REST-API/MCP und [Aufbewahrung](retention.md) funktionieren wie bei den anderen Datenbanken. Gedacht für kleine bis mittlere Anlagen; für viele Variablen im Sekundentakt über Jahre sind InfluxDB, PostgreSQL oder SQL Server besser.

* **Neuinstallation:** Gibt es beim ersten Start weder Verbindung noch Datenbank, legt der Collector „Interne Datenbank“ einmalig an (wird sie gelöscht, kommt sie nicht wieder). Mit der Umgebungsvariable `INTERNAL_DB=0` unterbleibt das; mit `INFLUX_URL` wird wie bisher nur InfluxDB angelegt. Bestehende Installationen bleiben unverändert, die interne Datenbank lässt sich dort über **+ Neue Datenbank** ergänzen.
* **Werte ab Werk:** Höchstgröße **1024 MB** (0 = unbegrenzt), Aufbewahrung eingeschaltet: Rohwerte 30 Tage, dann 5-min-Mittel, ab 365 Tagen Stundenmittel, nie nach Alter löschen. Alles im Formular änderbar.
* **Reserve:** Die interne Datenbank lässt auf dem Datenträger 1 GB frei (auf kleinen Datenträgern 5 %), weil dort auch die Konfiguration liegt. Ist die Reserve erreicht, ersetzen neue Werte die ältesten, auch bei Höchstgröße 0.
* **Höchstgröße erreicht:** Das Ziel löscht die ältesten Werte, bis wieder 10 % frei sind (die letzte Stunde bleibt) und meldet das im Protokoll.
* **Format:** Tabellen `serien` und `werte` (Zeit in ms UTC), ca. 26 Byte je Wert (1,3 Mio. Werte ≈ 34 MB). Ein erneut geschriebener Wert (gleiche Reihe, gleicher Zeitpunkt, z. B. aus dem Puffer) ersetzt den alten.
* **Dateiname:** nur ein Name im Datenordner (Endung `.db`, `.sqlite`, `.sqlite3`, nicht `collector.db`, keine unter Windows reservierten Namen wie `nul`); jede Datei kann nur ein Ziel verwenden; die Datei ist nur für den Collector-Benutzer lesbar.
* Die Messwerte sind **nicht** in der [Konfig-Sicherung](backup.md). Grafana: nur über ein SQLite-Plugin (z. B. `frser-sqlite-datasource`), keine fertigen Dashboards.

## InfluxDB 2.x

* **Measurement** = Verbindungsname (oder eigenes, pro Verbindung oder Variable), **Tag** `connection=<Verbindungsname>` plus eigene Tags, **Feld** = Variablenname, Wert × Faktor + Offset.
* Alle Zahlen werden als Float geschrieben, damit es keine Feldtyp-Konflikte gibt.
* **Einheit als Tag „unit“ schreiben** (Standard aus): schreibt die Einheit der Variable als Tag `unit`. Achtung: ein zusätzlicher Tag legt für bestehende Reihen eine neue Serie an.
* **Aufbewahrung und Verdichtung** (Standard aus) – siehe [eigene Seite](retention.md).
* Token in InfluxDB unter *Load Data → API Tokens* anlegen (Schreibrecht auf den Bucket genügt; Leserecht für den Verlauf).
* **InfluxDB 1.8:** Token als `benutzer:passwort`, Bucket als `datenbank/autogen`, Organisation leer.

Beispiel-Abfrage (Flux):

```
from(bucket: "Datacollector")
  |> range(start: -24h)
  |> filter(fn: (r) => r._measurement == "Fronius" and r._field == "P_PV")
```

<!-- AUTO:target:influxdb -->
**InfluxDB 2.x** – Measurement = Verbindungsname, Tags = connection + eigene Tags, Felder = Variablen. InfluxDB 1.8: Token als benutzer:passwort, Bucket als datenbank/autogen, Organisation leer.

*Einstellungen der Datenbank*

| Feld | Standard | Hinweis |
|---|---|---|
| URL (Pflichtfeld) |  | z. B. http://192.168.178.60:8086 |
| Organisation |  |  |
| Bucket (Pflichtfeld) |  |  |
| API-Token |  | 🔒 wird nie angezeigt oder exportiert |
| Einheit als Tag „unit“ schreiben | `False` | Schreibt die Einheit der Variable (W, kWh, °C …) als Tag unit. Grafana zeigt sie dann im Namen an. Achtung: Für bestehende Reihen entsteht beim Einschalten eine neue Serie (anderer Tag-Satz). |
| Aufbewahrung und Verdichtung | `False` | Alte Rohwerte zu Mittelwerten zusammenfassen. Läuft erst nach Vorschau und Bestätigung. |
| Rohwerte behalten (Tage) | `30` |  |
| Danach verdichten auf | `1 min` | Mittelwert je Intervall; Zähler: Höchstwert · Auswahl: `1 min`, `5 min`, `15 min`, `1 h` |
| Stundenmittel ab (Tage, 0 = aus) | `365` |  |
| Löschen nach (Tage, 0 = nie) | `0` | Löscht alle Werte dieses Ziels, die älter sind |
<!-- /AUTO -->

## InfluxDB 3.x (Core und Enterprise)

Eigener Typ neben „InfluxDB 2.x“: URL mit Port **8181**, **Datenbank** und **API-Token** (Organisation und Bucket gibt es nicht). Verlauf, Verbrauch, Dashboard, Berichte, Auslastung, [REST-API](api.md) und [MCP](mcp.md) funktionieren wie bei den anderen Datenbanken. Getestet mit InfluxDB 3 Core 3.12.4, Enterprise ist ungetestet. Beim Umstieg lassen sich die bisherigen Werte [übernehmen](#alte-werte-ubernehmen).

* **Datenmodell:** Tabelle = Measurement, Tag `connection` plus eigene Tags, je Variable eine Spalte. Eine Variable darf nicht `time` heißen. Wechselt eine Variable den Typ (z. B. Zahl zu Text), lehnt InfluxDB 3 nur diesen Wert ab, die übrigen werden geschrieben.
* **Grenzen von Core:** 5 Datenbanken, 2000 Tabellen, 500 Spalten je Tabelle. Eine Verbindung mit mehr Variablen auf mehrere Measurements aufteilen; was nicht passt, wird als verworfen gezählt und gemeldet.
* **Lange Zeiträume mit Core:** Core lässt je Abfrage nur 432 Dateien zu (rund 72 h). Der Collector fragt längere Zeiträume in Abschnitten ab und rechnet sie zusammen. Gemessen mit 173.000 Zeilen über 60 Tage: 4 s für 1 Variable, 9 s für 20.
* **Schreiben:** rund 20.000 Werte/s gemessen. Der Server bestätigt jeden Stapel erst nach bis zu 1 s, deshalb zeigt die Diagnose hier eine höhere Schreiblast als bei anderen Datenbanken.
* **Aufbewahrung:** nur über *Werte behalten (Tage)* und nur, wenn der Collector die Datenbank anlegt. [Verdichten](retention.md) ist nicht möglich, weil InfluxDB 3 keine einzelnen Werte löscht.
* Fertige Grafana-Dashboards gibt es noch nicht (die vorhandenen verwenden Flux). Die Umgebungsvariablen `INFLUX_*` legen weiterhin InfluxDB 2.x an.

<!-- AUTO:target:influxdb3 -->
**InfluxDB 3.x (Core/Enterprise)** – Tabelle = Verbindungsname, Tags = connection + eigene Tags, Spalten = Variablen. InfluxDB 3 Core erlaubt höchstens 5 Datenbanken und 500 Spalten je Tabelle: Verbindungen mit mehr Variablen auf mehrere Measurements aufteilen.

*Einstellungen der Datenbank*

| Feld | Standard | Hinweis |
|---|---|---|
| URL (Pflichtfeld) |  | z. B. http://192.168.178.60:8181 |
| Datenbank (Pflichtfeld) |  | Nur Buchstaben, Ziffern, _ und -. Fehlt sie, wird sie beim ersten Schreiben angelegt. |
| API-Token |  | 🔒 wird nie angezeigt oder exportiert |
| Werte behalten (Tage, 0 = unbegrenzt) | `0` | Gilt nur, wenn der Collector die Datenbank anlegt. InfluxDB 3 Core kann die Aufbewahrungsdauer später nicht mehr ändern. Verdichten alter Werte ist mit InfluxDB 3 nicht möglich. |
| Einheit als Tag „unit“ schreiben | `False` | Schreibt die Einheit der Variable (W, kWh, °C …) als Tag unit. Grafana zeigt sie dann im Namen an. Achtung: Für bestehende Reihen entsteht beim Einschalten eine neue Serie (anderer Tag-Satz). |
<!-- /AUTO -->

## MSSQL, MariaDB, PostgreSQL

In der Datenbank-Einstellung werden zwei Dinge gewählt:

* **Tabellen:** *Eine Tabelle für alle Werte* (Name im Feld *Tabelle*, Standard `messwerte`) oder *Eigene Tabelle je Measurement*. Dann bestimmt das Feld **Measurement / Tabelle** der Verbindung oder einzelner Variablen die Tabelle, z. B. Verbindung „Fronius“ mit Measurement `pv` → Tabelle `pv`. Optional mit Präfix (`dc_` → `dc_pv`). Namen werden vereinfacht: klein, Umlaute ausgeschrieben, Sonderzeichen `_` („PV Anlage“ → `pv_anlage`).
* **Format:** *Zeilen* (eine Zeile pro Wert) oder *Spalten* (eine Zeile pro Zeitpunkt, jede Variable eine Spalte – in Excel/Grafana oft übersichtlicher).

**Fehlende Tabellen werden automatisch angelegt**, im Spaltenformat auch fehlende Spalten, im Zeilenformat die Spalte `einheit` (per `ALTER TABLE … ADD` beim ersten Schreiben; fehlt dafür das Recht, wird ohne Einheit weitergeschrieben). Vorhandene Daten werden nie verändert oder gelöscht – außer mit eingeschalteter und bestätigter [Aufbewahrung und Verdichtung](retention.md).

### Zeilenformat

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
| `einheit` | [Einheit der Variable](writing.md#einheit-je-variable), z. B. `kWh` (VARCHAR(16), leer wenn keine) |

### Spaltenformat

`id`, `zeit` (UTC), `verbindung`, `tags` und je Variable eine Spalte. Heißt eine Variable wie eine feste Spalte, bekommt sie ein `v_` davor. Der Spaltentyp richtet sich nach dem ersten Wert (Zahl oder Text).

```sql
-- letzter Wert je Feld (PostgreSQL, Zeilenformat)
SELECT DISTINCT ON (verbindung, feld) verbindung, feld, zeit, wert_num
FROM messwerte ORDER BY verbindung, feld, zeit DESC;

-- Spaltenformat, Tabelle pv
SELECT zeit, leistung, energie_heute FROM pv ORDER BY zeit DESC LIMIT 10;
```

**Rechte:** `CREATE TABLE`, im Spaltenformat `ALTER TABLE`, dazu `INSERT` und `SELECT` (für den Verlauf). Wer keine Schemarechte vergeben will, legt die Tabellen vorher selbst an.

### Microsoft SQL Server

* *Anmeldung:* SQL-Server-Login, Windows-Benutzer (`FIRMA\benutzer` + Passwort) oder **Windows (Konto des Programms/Dienstes)** – dann meldet sich der Collector mit dem Konto an, unter dem er läuft (Dienstkonto, gMSA oder bei LocalSystem das Computerkonto `FIRMA\SERVER$`).
* Benannte Instanz über *Instanzname* (SQL Browser muss laufen) oder direkt mit Port.
* *SSL:* Ohne `require` ist oft nur die Anmeldung verschlüsselt, nicht die Daten. Vor einem Angreifer, der sich als Server ausgibt, schützt nur `verify-full` (bei eigener CA mit *CA-Zertifikat (Datei)*).
* Geschrieben wird per **Bulk Copy** (BCP, ein Stapel pro Rundlauf statt einer Zeile pro Rundlauf, deutlich schneller bei vielen Werten). Es genügt das Recht `INSERT`, Trigger und Constraints der Tabelle greifen wie bei einem normalen INSERT, die Tabelle wird nicht gesperrt. Zeilen über ~8 KB (z. B. sehr lange Tags) und leere Texte gehen per INSERT. Lehnt der Server Bulk Copy ab, schreibt der Collector diesen Stapel per INSERT, meldet das einmal im Log und versucht BCP nach 10 Minuten erneut.

<!-- AUTO:target:mssql -->
**Microsoft SQL Server** – Zeilenformat (eine Zeile pro Wert) oder Spaltenformat (eine Spalte pro Variable), in eine Tabelle oder eine Tabelle je Measurement. Fehlende Tabellen/Spalten werden automatisch angelegt.

*Einstellungen der Datenbank*

| Feld | Standard | Hinweis |
|---|---|---|
| Server (Pflichtfeld) |  |  |
| Port | `1433` |  |
| Datenbank (Pflichtfeld) |  |  |
| Benutzer (bei SQL-Login) |  |  |
| Passwort (bei SQL-Login) |  | 🔒 wird nie angezeigt oder exportiert |
| Instanzname |  | Nur bei benannter Instanz ohne festen Port |
| Anmeldung | `SQL-Server-Login` | Windows: nur wenn der Collector unter Windows läuft. 'Konto des Dienstes' = integrierte Anmeldung ohne Passwort. · Auswahl: `SQL-Server-Login`, `Windows (Konto des Programms/Dienstes)`, `Windows-Benutzer (DOMÄNE\Benutzer)` |
| SSL | `prefer` | prefer = verschlüsselt, soweit der Server es von sich aus anbietet; require = nur verschlüsselt; verify-full = zusätzlich Zertifikat und Servername prüfen (empfohlen) · Auswahl: `prefer`, `require`, `verify-full` |
| CA-Zertifikat (Datei) |  | PEM-Datei im Datenordner, nur für verify-full mit eigener CA |
| Tabellen | `Eine Tabelle für alle Werte` | „Je Measurement“: Tabellenname = Measurement der Verbindung bzw. Variable (z. B. Measurement „pv“ → Tabelle pv). So lassen sich Werte auf mehrere Tabellen verteilen. · Auswahl: `Eine Tabelle für alle Werte`, `Eigene Tabelle je Measurement` |
| Tabelle | `messwerte` | Bei „Eine Tabelle“: deren Name. Wird automatisch angelegt, falls nicht vorhanden. |
| Präfix für Tabellennamen |  | Nur bei „je Measurement“, z. B. dc_ → dc_pv, dc_wallbox |
| Format | `Zeilen: eine Zeile pro Wert` | Spalten: je Zeitpunkt eine Zeile, jede Variable eine eigene Spalte (neue Variablen = neue Spalte, automatisch). · Auswahl: `Zeilen: eine Zeile pro Wert`, `Spalten: eine Spalte pro Variable` |
| Aufbewahrung und Verdichtung | `False` | Alte Rohwerte zu Mittelwerten zusammenfassen. Läuft erst nach Vorschau und Bestätigung. |
| Rohwerte behalten (Tage) | `30` |  |
| Danach verdichten auf | `1 min` | Mittelwert je Intervall; Zähler: Höchstwert · Auswahl: `1 min`, `5 min`, `15 min`, `1 h` |
| Stundenmittel ab (Tage, 0 = aus) | `365` |  |
| Löschen nach (Tage, 0 = nie) | `0` | Löscht alle Werte dieses Ziels, die älter sind |
<!-- /AUTO -->

### MariaDB / MySQL

* *SSL* `verify-full` prüft Zertifikat und Servernamen.
* Benutzer mit `sha256_password`, `mysql_clear_password` oder PAM (`dialog`), z. B. bei Anmeldung über LDAP, übertragen das Passwort selbst: Der Collector verbindet dann nur mit `verify-full`. `mysql_native_password`, `caching_sha2_password` und `ed25519` gehen mit jeder Einstellung. Vor einem Rechner, der sich im Netz als Datenbank ausgibt, schützt aber nur `verify-full`.

<!-- AUTO:target:mariadb -->
**MariaDB / MySQL** – Zeilenformat (eine Zeile pro Wert) oder Spaltenformat (eine Spalte pro Variable), in eine Tabelle oder eine Tabelle je Measurement. Fehlende Tabellen/Spalten werden automatisch angelegt.

*Einstellungen der Datenbank*

| Feld | Standard | Hinweis |
|---|---|---|
| Server (Pflichtfeld) |  |  |
| Port | `3306` |  |
| Datenbank (Pflichtfeld) |  |  |
| Benutzer (Pflichtfeld) |  |  |
| Passwort |  | 🔒 wird nie angezeigt oder exportiert |
| SSL | `prefer` | prefer = verschlüsselt, soweit der Server es von sich aus anbietet; require = nur verschlüsselt; verify-full = zusätzlich Zertifikat und Servername prüfen (empfohlen) · Auswahl: `prefer`, `require`, `verify-full` |
| CA-Zertifikat (Datei) |  | PEM-Datei im Datenordner, nur für verify-full mit eigener CA |
| Tabellen | `Eine Tabelle für alle Werte` | „Je Measurement“: Tabellenname = Measurement der Verbindung bzw. Variable (z. B. Measurement „pv“ → Tabelle pv). So lassen sich Werte auf mehrere Tabellen verteilen. · Auswahl: `Eine Tabelle für alle Werte`, `Eigene Tabelle je Measurement` |
| Tabelle | `messwerte` | Bei „Eine Tabelle“: deren Name. Wird automatisch angelegt, falls nicht vorhanden. |
| Präfix für Tabellennamen |  | Nur bei „je Measurement“, z. B. dc_ → dc_pv, dc_wallbox |
| Format | `Zeilen: eine Zeile pro Wert` | Spalten: je Zeitpunkt eine Zeile, jede Variable eine eigene Spalte (neue Variablen = neue Spalte, automatisch). · Auswahl: `Zeilen: eine Zeile pro Wert`, `Spalten: eine Spalte pro Variable` |
| Aufbewahrung und Verdichtung | `False` | Alte Rohwerte zu Mittelwerten zusammenfassen. Läuft erst nach Vorschau und Bestätigung. |
| Rohwerte behalten (Tage) | `30` |  |
| Danach verdichten auf | `1 min` | Mittelwert je Intervall; Zähler: Höchstwert · Auswahl: `1 min`, `5 min`, `15 min`, `1 h` |
| Stundenmittel ab (Tage, 0 = aus) | `365` |  |
| Löschen nach (Tage, 0 = nie) | `0` | Löscht alle Werte dieses Ziels, die älter sind |
<!-- /AUTO -->

### PostgreSQL

* *SSL* `verify-full` (mit CA-Datei) prüft Zertifikat und Servernamen.
* Verlangt der Server das Passwort im Klartext (`password`, `ldap`, `pam` oder `radius` in `pg_hba.conf`), verbindet der Collector nur mit `verify-ca` oder `verify-full`. `scram-sha-256` und `md5` gehen mit jeder Einstellung.

<!-- AUTO:target:postgres -->
**PostgreSQL** – Zeilenformat (eine Zeile pro Wert) oder Spaltenformat (eine Spalte pro Variable), in eine Tabelle oder eine Tabelle je Measurement. Fehlende Tabellen/Spalten werden automatisch angelegt.

*Einstellungen der Datenbank*

| Feld | Standard | Hinweis |
|---|---|---|
| Server (Pflichtfeld) |  |  |
| Port | `5432` |  |
| Datenbank (Pflichtfeld) |  |  |
| Benutzer (Pflichtfeld) |  |  |
| Passwort |  | 🔒 wird nie angezeigt oder exportiert |
| SSL | `prefer` | verify-full = Zertifikat und Servername prüfen (empfohlen) · Auswahl: `disable`, `prefer`, `require`, `verify-ca`, `verify-full` |
| CA-Zertifikat (Datei) |  | PEM-Datei im Datenordner, nur für verify-ca/verify-full mit eigener CA |
| Tabellen | `Eine Tabelle für alle Werte` | „Je Measurement“: Tabellenname = Measurement der Verbindung bzw. Variable (z. B. Measurement „pv“ → Tabelle pv). So lassen sich Werte auf mehrere Tabellen verteilen. · Auswahl: `Eine Tabelle für alle Werte`, `Eigene Tabelle je Measurement` |
| Tabelle | `messwerte` | Bei „Eine Tabelle“: deren Name. Wird automatisch angelegt, falls nicht vorhanden. |
| Präfix für Tabellennamen |  | Nur bei „je Measurement“, z. B. dc_ → dc_pv, dc_wallbox |
| Format | `Zeilen: eine Zeile pro Wert` | Spalten: je Zeitpunkt eine Zeile, jede Variable eine eigene Spalte (neue Variablen = neue Spalte, automatisch). · Auswahl: `Zeilen: eine Zeile pro Wert`, `Spalten: eine Spalte pro Variable` |
| Aufbewahrung und Verdichtung | `False` | Alte Rohwerte zu Mittelwerten zusammenfassen. Läuft erst nach Vorschau und Bestätigung. |
| Rohwerte behalten (Tage) | `30` |  |
| Danach verdichten auf | `1 min` | Mittelwert je Intervall; Zähler: Höchstwert · Auswahl: `1 min`, `5 min`, `15 min`, `1 h` |
| Stundenmittel ab (Tage, 0 = aus) | `365` |  |
| Löschen nach (Tage, 0 = nie) | `0` | Löscht alle Werte dieses Ziels, die älter sind |
<!-- /AUTO -->

### TimescaleDB

Eigener Typ „TimescaleDB (PostgreSQL)“ für PostgreSQL mit der Erweiterung TimescaleDB (mindestens 2.14, getestet mit 2.32.3 auf PostgreSQL 18.7). Tabellen- und Spaltenformat, Verlauf, Aufbewahrung, REST-API, MCP und die PostgreSQL-[Grafana-Dashboards](grafana.md) funktionieren wie bei PostgreSQL.

* Tabellen werden nach Zeit in Abschnitte geteilt (Hypertable, ohne Spalte `id`) und ältere Abschnitte im Hintergrund von der Datenbank komprimiert, sobald ein ganzer Abschnitt alt genug ist.
* **Platz:** gemessen 10–15 statt 184 Byte je Wert (864.000 Werte, 40 Variablen, Zeilenformat), der Verlauf bleibt gleich schnell oder schneller.
* **Docker-Image:** `timescale/timescaledb:latest-pg18`. Die Ausgabe mit `-oss` im Namen kann nicht komprimieren, der Verbindungstest weist darauf hin. Die Erweiterung schaltet der Collector in der Datenbank selbst ein, sofern der Benutzer das darf.
* **„must be preloaded“:** Lädt der Server die Erweiterung nicht (z. B. Datenordner mit einem Image ohne TimescaleDB angelegt), nennt der Verbindungstest die Ursache und den nötigen Befehl (`ALTER SYSTEM SET shared_preload_libraries = 'timescaledb';`, danach den Datenbank-Container neu starten).
* **Vorhandene Tabellen** vom Typ „PostgreSQL“ mit Werten werden nicht automatisch umgebaut. Entweder einen anderen Tabellennamen wählen oder bei angehaltenem Schreiben einmalig ausführen (vorher sichern, sperrt die Tabelle):

```sql
ALTER TABLE messwerte DROP COLUMN id;
SELECT create_hypertable('messwerte', 'zeit', chunk_time_interval => INTERVAL '7 days',
                         create_default_indexes => false, migrate_data => true);
```

<!-- AUTO:target:timescaledb -->
**TimescaleDB (PostgreSQL)** – PostgreSQL mit der Erweiterung TimescaleDB: Tabellen werden nach Zeit geteilt und ältere Werte automatisch komprimiert (deutlich weniger Speicher). Für PostgreSQL ohne die Erweiterung den Typ „PostgreSQL“ wählen.

*Einstellungen der Datenbank*

| Feld | Standard | Hinweis |
|---|---|---|
| Server (Pflichtfeld) |  |  |
| Port | `5432` |  |
| Datenbank (Pflichtfeld) |  |  |
| Benutzer (Pflichtfeld) |  |  |
| Passwort |  | 🔒 wird nie angezeigt oder exportiert |
| SSL | `prefer` | verify-full = Zertifikat und Servername prüfen (empfohlen) · Auswahl: `disable`, `prefer`, `require`, `verify-ca`, `verify-full` |
| CA-Zertifikat (Datei) |  | PEM-Datei im Datenordner, nur für verify-ca/verify-full mit eigener CA |
| Komprimieren nach (Tage, 0 = aus) | `7` | Komprimierte Werte bleiben normal lesbar. Komprimiert wird ein Abschnitt erst, wenn alle seine Werte so alt sind. |
| Abschnittslänge (Tage) | `7` | Gilt für neue Abschnitte. 7 passt für die meisten Anlagen, bei mehreren Tausend Variablen im Sekundentakt besser 1. |
| Tabellen | `Eine Tabelle für alle Werte` | „Je Measurement“: Tabellenname = Measurement der Verbindung bzw. Variable (z. B. Measurement „pv“ → Tabelle pv). So lassen sich Werte auf mehrere Tabellen verteilen. · Auswahl: `Eine Tabelle für alle Werte`, `Eigene Tabelle je Measurement` |
| Tabelle | `messwerte` | Bei „Eine Tabelle“: deren Name. Wird automatisch angelegt, falls nicht vorhanden. |
| Präfix für Tabellennamen |  | Nur bei „je Measurement“, z. B. dc_ → dc_pv, dc_wallbox |
| Format | `Zeilen: eine Zeile pro Wert` | Spalten: je Zeitpunkt eine Zeile, jede Variable eine eigene Spalte (neue Variablen = neue Spalte, automatisch). · Auswahl: `Zeilen: eine Zeile pro Wert`, `Spalten: eine Spalte pro Variable` |
| Aufbewahrung und Verdichtung | `False` | Alte Rohwerte zu Mittelwerten zusammenfassen. Läuft erst nach Vorschau und Bestätigung. |
| Rohwerte behalten (Tage) | `30` |  |
| Danach verdichten auf | `1 min` | Mittelwert je Intervall; Zähler: Höchstwert · Auswahl: `1 min`, `5 min`, `15 min`, `1 h` |
| Stundenmittel ab (Tage, 0 = aus) | `365` |  |
| Löschen nach (Tage, 0 = nie) | `0` | Löscht alle Werte dieses Ziels, die älter sind |
<!-- /AUTO -->

## Alte Werte übernehmen

Beim Wechsel der Datenbank (z. B. von InfluxDB auf TimescaleDB oder von der internen Datenbank auf SQL Server) kopiert der Collector die bisherigen Werte. Quelle und Ziel können jeder Datenbanktyp dieser Seite sein, SQL im Zeilen- und Spaltenformat. Starten und anhalten kann nur ein Admin.

1. Neue Datenbank anlegen. Die Quelle muss ebenfalls noch angelegt sein.
2. Reiter **Datenbanken** → **Ziel** wählen → Karte **Alte Werte übernehmen**.
3. **Quelle** wählen, optional **Werte ab** (leer = alle), dann **Vorschau**: Anzahl der Werte je Verbindung und Measurement, Zeitraum und Warnungen. Die Vorschau schreibt nichts.
4. **Übernahme starten**. Fortschritt und Anzahl stehen in derselben Karte.

* **Läuft im Hintergrund**, der Collector schreibt normal weiter. Die Quelle wird nur gelesen.
* **Was übernommen wird:** alles, was der Collector geschrieben hat, auch von gelöschten oder umbenannten Variablen. Fremde Daten in derselben Datenbank nicht. Die jüngste Minute bleibt außen vor; ein späterer zweiter Lauf holt neue Werte nach.
* **Keine doppelten Werte:** Schon vorhandene Werte werden ausgelassen, auch wenn beide Datenbanken parallel beschrieben werden. Nach **Anhalten**, Verbindungsabbruch oder Neustart geht es an derselben Stelle weiter. *Alles erneut vergleichen* prüft auch schon übernommene Zeiträume noch einmal. Bei Fehlern wird ein Abschnitt bis zu 8-mal versucht, dann bricht die Übernahme mit Meldung ab.
* **Einheit:** aus der Quelle, sonst aus der heutigen Einstellung der Variable.
* **Aufbewahrung:** Die [Verdichtung](retention.md) beider Datenbanken ruht währenddessen. Hat das Ziel eine bestätigte Verdichtung, gilt sie danach auch für die übernommenen Werte; was älter als *Löschen nach* ist, wird nicht kopiert. TimescaleDB komprimiert fertige Abschnitte gleich.
* **Ja/Nein-Werte** stehen in SQL-Datenbanken als 1/0. Nach InfluxDB werden daraus wieder Ja/Nein-Werte, wenn die Variable im Ziel schon so vorliegt oder gerade gelesen wird. Werte, deren Datentyp nicht zum Ziel passt, werden ausgelassen, gezählt und begründet.
* **Spaltenformat mit einer gemeinsamen Tabelle** speichert kein Measurement und Namen nur gekürzt. Der Collector ergänzt beides aus der Konfiguration; bei gelöschten Verbindungen gelten Verbindungs- und Spaltenname.
* **Interne Datenbank als Ziel:** Reicht die Höchstgröße nicht, startet die Übernahme nicht, weil sonst die ältesten Werte wieder gelöscht würden.
* Gemessen wurden 18.000 bis 56.000 Werte/s, je nach Datenbankpaar.
* Den Stand zeigen auch `GET /api/v1/migration` ([REST-API](api.md)) und `get_migration` ([MCP](mcp.md)).

## Auslastung der Datenbanken

Die [Diagnose-Seite](diagnostics.md#diagnose-seite) und der Reiter Datenbanken zeigen den belegten Speicher, das Wachstum pro Tag und eine Schätzung, wann die Datenbank voll ist, dazu Schreiblast und Schreibdauer. Abfrage alle 10 Minuten aus den Systemtabellen. Fehlt das Recht (z. B. InfluxDB-Token nur mit Schreibrecht), steht das in der Anzeige; das Schreiben läuft weiter.

* Grenze: interne Datenbank = Höchstgröße bzw. freier Speicher auf dem Datenträger; SQL Server = Express Edition (10 GB, ab SQL Server 2025 50 GB) oder Höchstgröße der Dateien. InfluxDB, PostgreSQL, TimescaleDB und MariaDB melden nur die Größe (InfluxDB 3 ohne die jüngsten, noch nicht in Dateien geschriebenen Werte), InfluxDB 1.x gar nichts.
* Benachrichtigung „Datenbank fast voll“: siehe [Benachrichtigung](notifications.md).

## Grafana

Alle Datenbanken lassen sich direkt in Grafana als Datenquelle einbinden. Bei InfluxDB nach `_measurement` und `connection` filtern, bei SQL die Tabellen wie oben abfragen.

Lese-Abfragen an PostgreSQL, MSSQL und MariaDB brechen nach 30 s ab.

## Verlauf bei geändertem Measurement (SQL, Zeilenformat)

Der Verlauf filtert nach Measurement und nutzt den Index (measurement, feld, zeit). Bei „Eine Tabelle für alle Werte“ erscheinen Werte unter einem **früheren Measurement-Namen** daher nicht mehr automatisch im Verlauf (wie bei InfluxDB). Abrufbar bleiben sie über `measurement` in der [API](api.md) bzw. den [MCP-Werkzeugen](mcp.md) (`list_stored_variables` zeigt, was gespeichert ist).

Neue Tabellen im Zeilenformat bekommen unter SQL Server einen Index, aus dem der Verlauf allein beantwortet wird. Für bestehende Tabellen siehe [Index für den Verlauf](retention.md#index-fur-den-verlauf-sql-server-bestehende-tabellen).
