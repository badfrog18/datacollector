# Sicherheit

* **Anmeldung immer aktiv**, Rollen werden bei jedem Aufruf im Server geprüft ([Benutzer](users.md)).
* **Passwörter, Tokens und Header-Werte** von Geräten und Datenbanken zeigt die Oberfläche nie an. Ändert sich Adresse, Port oder Verschlüsselung einer Verbindung, muss das Passwort neu eingegeben werden – so kann niemand eine Verbindung auf einen eigenen Rechner umbiegen und sich das Passwort schicken lassen. Dasselbe gilt für die „Zusätzlichen Header“ von HTTP-Verbindungen: die Werte erscheinen als `********` (Namen bleiben sichtbar), auch in `GET /api/connections`.
* Ebenso muss das Passwort beim Wechsel des Verbindungs- oder Datenbanktyps neu eingegeben werden. Zugangsdaten in Adressen und im Body einer HTTP-Verbindung werden wie Passwörter maskiert.
* **Export** enthält keine Passwörter, Tokens und HTTP-Header.
* **Konfig-Sicherungen** enthalten dagegen Passwörter/Tokens und Passwort-Hashes (ohne Sitzungen), damit das Wiederherstellen vollständig ist. Nur Admins können sie herunterladen, hochladen und einspielen; Dateien sind 0600, der Ordner 0700. Hochgeladene Dateien werden vor dem Einspielen geprüft (SQLite, Integrität, Tabellen, keine Trigger/Views, Version). Siehe [Konfig-Sicherung](backup.md).
* **API-Tokens** ([REST-API](api.md), [MCP](mcp.md)): nur als SHA-256 gespeichert, höchstens die Rechte ihres Benutzers, Umfang *nur lesen* oder *lesen und ändern*, mit Ablauf und widerrufbar. Mit Token gesperrt: Benutzer/Tokens verwalten, Domänen-Anmeldung, eigenes Passwort sowie Sicherungen herunterladen, hochladen, wiederherstellen und Sicherungs-Einstellungen. Lese-Tokens lösen keine Tests, kein Durchsuchen und keinen ETS-Import aus. Falsche Tokens sperren keine Adresse (zu lang zum Raten).
* **Domänenbenutzer:** Sitzungen sind absolut begrenzt (Standard 12 h) und werden alle 15 min per Dienstkonto gegen das Verzeichnis geprüft; gesperrte, abgelaufene oder aus den Gruppen entfernte Konten verlieren Sitzung und API-Tokens. Bei Ausfall der Domäne gilt eine Kulanzzeit (24 h), danach Sperre ([Benutzer](users.md)).
* **Anmeldung:** Die Antwort verrät nicht, ob es einen Benutzer gibt oder ob er deaktiviert ist; gleichzeitige Versuche umgehen die Sperre nicht.
* **MCP** (`/mcp`): kein Löschen, kein Schreiben auf Geräte, 120 Aufrufe je Token und Minute, Antworten ohne Zugangsdaten.
* **Logs:** Passwörter und Tokens in Adressen werden vor dem Speichern entfernt; Änderungsprotokoll, dessen Export und die Aufbewahrung der Logs sind Admins vorbehalten ([Diagnose](diagnostics.md#fehler-und-warnungen)).
* **Anfragegröße begrenzt:** Anmeldung und Ersteinrichtung höchstens 64 KB und nur mit `Content-Length`, Betrachter 1 MB, Datei-Uploads 70 MB, alle übrigen Aufrufe 16 MB; gezählt wird beim Lesen, auch ohne Längenangabe. Antworten von Geräten sind ebenfalls begrenzt (32 MB je Antwort).
* **`/health`** liefert ohne Anmeldung nur den Gesamtzustand; Details und `/metrics` nur mit Token und ohne Adressen, Fehlertexte oder Zugangsdaten ([Health-Check](monitoring.md)).
* **Zusätzliches Sicherungsziel:** Sicherungen standardmäßig AES-256-verschlüsselt, Passphrase nie im Protokoll oder in der Oberfläche ([Konfig-Sicherung](backup.md)).
* **Formeln** werden mit einem eigenen Parser ausgewertet, nie mit `eval` – über eine Formel lässt sich kein Code ausführen.
* **Verbindungstest/Diagnose:** nur Admin und Bearbeiter; Ping läuft ohne Shell und nur mit geprüfter IP-Adresse, Passwörter in Fehlermeldungen werden maskiert.
* **CSRF-Schutz** (eigener Kopf + Origin-Prüfung), Sicherheits-Header (CSP, `X-Frame-Options`), optional `ALLOWED_HOSTS`. Bei HTTPS (direkt oder per Reverse-Proxy mit `X-Forwarded-Proto: https`) zusätzlich `Strict-Transport-Security` (HSTS, 1 Jahr).
* **HTTPS:** Docker/Pi mit `HTTPS=1` (selbstsigniertes Zertifikat in `<Datenordner>/tls/`, Fingerprint im Log) oder eigenes Zertifikat mit `TLS_CERT`/`TLS_KEY`. Windows: Häkchen *HTTPS* beim Web-Zugang. Für Zugriff aus dem Internet einen Reverse-Proxy (z. B. Nginx Proxy Manager, SWAG) davorschalten.
* **Docker** läuft als `PUID`/`PGID` (Standard 99/100), nicht als root. Durchgereichte USB-Geräte bekommen automatisch die nötige Gruppe.
* **Dateirechte:** Konfiguration und Puffer nur für den Collector lesbar. Der Windows-Dienst setzt seinen Datenordner auf *nur SYSTEM und Administratoren*.
* **Windows-Dienstkonto:** am besten gMSA oder eigenes Dienstkonto mit minimalen Rechten; Passwort nicht auf der Kommandozeile angeben.
* **TLS-Prüfung:** HTTP-Quellen prüfen Zertifikate; S7CommPlus merkt sich das SPS-Zertifikat; PostgreSQL, TimescaleDB, SQL Server und MariaDB/MySQL mit `verify-full`; ohne diese Prüfung könnte sich ein Rechner im Netz als Server ausgeben und bei SQL Server und MariaDB/MySQL das Passwort abfangen; OPC UA mit Verschlüsselung merkt sich das Server-Zertifikat; MQTT und LDAP mit eigener CA.
* **SQL als Quelle:** nur Leseabfragen, nur Admins, Benutzer mit Leserechten verwenden.
* **KNX:** es wird nie auf den Bus geschrieben. ETS-Dateien werden nur gelesen, nicht gespeichert.
* **Sprachdateien** sind reine Daten und werden nie als HTML eingesetzt.
* Abhängigkeiten prüft Dependabot wöchentlich; GitHub Actions sind auf feste Commit-SHAs gepinnt.

Sicherheitslücken bitte als GitHub-Issue ohne Details melden.
