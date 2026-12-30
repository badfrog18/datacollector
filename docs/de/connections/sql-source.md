# SQL als Quelle

MSSQL, MariaDB und PostgreSQL können auch als **Verbindung** (Quelle) angelegt werden: Jede Variable ist eine `SELECT`-Abfrage, die erste Zeile wird gelesen (mehrere Spalten = mehrere Felder).

* Erlaubt ist nur eine einzelne Leseabfrage (`SELECT`/`WITH`, kein `;`, keine Befehle wie `EXEC`, `INTO`, `DELETE`). PostgreSQL und MariaDB werden zusätzlich im Nur-Lese-Modus verbunden, die Transaktion wird immer zurückgerollt.
* Trotzdem **einen Datenbank-Benutzer nur mit Leserechten** verwenden (MSSQL z. B. `db_datareader`) – die Prüfung ist nur eine Hilfe gegen Versehen.
* SQL-Quellen kann nur ein **Admin** anlegen und ändern.
* Auch **Variablen suchen** (zeigt alle Tabellen und Spalten) ist Admins vorbehalten.
* Nicht eindeutig lesbare Abfragen werden abgelehnt, z. B. `\'` in Texten bei MariaDB/MySQL (stattdessen `''` schreiben).
* **TLS:** *SSL* `verify-full` prüft Zertifikat und Servernamen. Verlangt der Server das Passwort im Klartext, verbindet der Collector nur mit geprüftem Zertifikat (PostgreSQL: `verify-ca`/`verify-full`, MariaDB/MySQL: `verify-full`).

Beispiel: `SELECT TOP 1 temperatur, druck FROM anlage ORDER BY zeit DESC` liefert die Felder `<name>.temperatur` und `<name>.druck`.

## Einstellungen

<!-- AUTO:conn:mssql -->
**Microsoft SQL Server** – Liest Werte per SQL-Abfrage aus MSSQL (Treiber: pymssql/FreeTDS).

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| Server (Pflichtfeld) |  |  |
| Port | `1433` |  |
| Datenbank (Pflichtfeld) |  |  |
| Benutzer |  |  |
| Passwort |  | 🔒 wird nie angezeigt oder exportiert |
| Instanzname |  | Nur bei benannter Instanz ohne festen Port, z. B. SQLEXPRESS |
| Anmeldung | `SQL-Server-Login` | Windows: nur wenn der Collector unter Windows läuft. 'Konto des Dienstes' = integrierte Anmeldung ohne Passwort. · Auswahl: `SQL-Server-Login`, `Windows (Konto des Programms/Dienstes)`, `Windows-Benutzer (DOMÄNE\Benutzer)` |
| SSL | `prefer` | prefer = verschlüsselt, soweit der Server es von sich aus anbietet; require = nur verschlüsselt; verify-full = zusätzlich Zertifikat und Servername prüfen (empfohlen) · Auswahl: `prefer`, `require`, `verify-full` |
| CA-Zertifikat (Datei) |  | PEM-Datei im Datenordner, nur für verify-full mit eigener CA |
| Timeout (s) | `10` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| SQL-Abfrage (Pflichtfeld) |  | Nur lesen (SELECT, eine Abfrage). Datenbank-Benutzer nur mit Leserechten verwenden (z. B. db_datareader)! Erste Zeile wird ausgewertet; mehrere Spalten = mehrere Felder. Beispiel: SELECT TOP 1 leistung, temperatur FROM messwerte ORDER BY zeit DESC |
<!-- /AUTO -->

<!-- AUTO:conn:mariadb -->
**MariaDB / MySQL** – Liest Werte per SQL-Abfrage aus MariaDB oder MySQL (Treiber: PyMySQL).

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| Server (Pflichtfeld) |  |  |
| Port | `3306` |  |
| Datenbank (Pflichtfeld) |  |  |
| Benutzer (Pflichtfeld) |  |  |
| Passwort |  | 🔒 wird nie angezeigt oder exportiert |
| SSL | `prefer` | prefer = verschlüsselt, soweit der Server es von sich aus anbietet; require = nur verschlüsselt; verify-full = zusätzlich Zertifikat und Servername prüfen (empfohlen) · Auswahl: `prefer`, `require`, `verify-full` |
| CA-Zertifikat (Datei) |  | PEM-Datei im Datenordner, nur für verify-full mit eigener CA |
| Timeout (s) | `10` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| SQL-Abfrage (Pflichtfeld) |  | Nur lesen (SELECT, eine Abfrage). Datenbank-Benutzer nur mit Leserechten verwenden (z. B. db_datareader)! Erste Zeile wird ausgewertet; mehrere Spalten = mehrere Felder. Beispiel: SELECT TOP 1 leistung, temperatur FROM messwerte ORDER BY zeit DESC |
<!-- /AUTO -->

<!-- AUTO:conn:postgres -->
**PostgreSQL** – Liest Werte per SQL-Abfrage aus PostgreSQL (Treiber: psycopg 3).

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| Server (Pflichtfeld) |  |  |
| Port | `5432` |  |
| Datenbank (Pflichtfeld) |  |  |
| Benutzer (Pflichtfeld) |  |  |
| Passwort |  | 🔒 wird nie angezeigt oder exportiert |
| SSL | `prefer` | verify-full = Zertifikat und Servername prüfen (empfohlen, ggf. CA-Datei angeben) · Auswahl: `disable`, `prefer`, `require`, `verify-ca`, `verify-full` |
| CA-Zertifikat (Datei) |  | Pfad zur PEM-Datei, nur bei verify-ca/verify-full nötig, wenn nicht öffentlich signiert |
| Timeout (s) | `10` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| SQL-Abfrage (Pflichtfeld) |  | Nur lesen (SELECT, eine Abfrage). Datenbank-Benutzer nur mit Leserechten verwenden (z. B. db_datareader)! Erste Zeile wird ausgewertet; mehrere Spalten = mehrere Felder. Beispiel: SELECT TOP 1 leistung, temperatur FROM messwerte ORDER BY zeit DESC |
<!-- /AUTO -->
