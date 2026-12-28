# Datencollector – Wiki

Der Datencollector liest Werte aus Steuerungen, Wechselrichtern, Wallboxen, Zählern und Smart-Home-Systemen und schreibt sie in eine oder mehrere Datenbanken (interne SQLite-Datenbank, InfluxDB 2.x und 3.x, Microsoft SQL Server, MariaDB/MySQL, PostgreSQL, TimescaleDB). Eingerichtet wird alles im Browser: Verbindung anlegen, Variablen anhaken, starten.

▶️ **Video:** [Vorstellung des Datencollectors auf YouTube](https://www.youtube.com/watch?v=XSsuayWTrSs)

![Verbindungen mit Live-Werten](../img/connections.png)

## Schnellstart

1. [Installation](installation.md) – Unraid, Docker, Windows oder Raspberry Pi
2. [Erste Schritte](getting-started.md) – erster Admin, Datenbank, erste Verbindung
3. [Verbindungstypen](connections/index.md) – Einstellungen, Beispiele und Fehlerbehebung je Gerät

## Themen

| Thema | Inhalt |
|---|---|
| [Datenbanken](databases.md) | InfluxDB und SQL, Tabellen- und Spaltenformat, Rechte, alte Werte übernehmen |
| [Schreiben und Puffer](writing.md) | Nur bei Änderung, Totzone, Puffer bei Ausfall, Massenänderungen, CSV |
| [Verlauf und Ansichten](history.md) | Diagramme, Zoom, CSV, voreingestellte Ansichten für Betrachter |
| [Android-App](android.md) | Dashboard, Widget und Alarm-Benachrichtigungen auf dem Handy, Kopplung per QR-Code |
| [Dashboard und App](dashboard.md) | Kacheln mit Live-Werten, Gauges, Verlaufslinien; als App installierbar (PWA) |
| [Verbrauchsberichte](reports.md) | PDF/CSV je Tag, Woche, Monat, Jahr – zeitgesteuert per Mail/Telegram |
| [Aufbewahrung und Verdichtung](retention.md) | Alte Rohwerte zu Mittelwerten zusammenfassen, sehr alte löschen |
| [Zähler](meters.md) | Strom, Wasser, Gas, Wärme: Verbrauch je Tag/Monat/Jahr, Zählertausch, Überlauf |
| [Benutzer und Anmeldung](users.md) | Rollen, Active Directory, Notfall-Zugang |
| [Grafana-Dashboards](grafana.md) | Fertige Dashboards für InfluxDB, PostgreSQL, MariaDB, MSSQL |
| [Benachrichtigung](notifications.md) | E-Mail, Telegram, Pushover, ntfy … bei Störungen, Grenzwert-Alarmen und Anomalie-Erkennung |
| [Verbindungstest und Diagnose](diagnostics.md) | Stufentest DNS → Port → Protokoll, Lesedauern, Schreibraten, Log der Fehler und Warnungen |
| [Health-Check und Prometheus](monitoring.md) | `/health`, `/metrics`, Uptime Kuma, Docker-HEALTHCHECK |
| [Konfig-Sicherung](backup.md) | Tägliche Sicherung, Wiederherstellen, zusätzlich auf SMB, S3 oder WebDAV |
| [REST-API und Tokens](api.md) | `/api/v1`, API-Tokens, OpenAPI-Doku unter `/api-docs` |
| [KI-Assistenten (MCP)](mcp.md) | Claude & Co. fragen den Collector direkt (`/mcp`) |
| [Updates](updates.md) | Update-Suche, Ein-Klick-Update unter Windows |
| [Sicherheit](security.md) | HTTPS, Rechte, Passwörter, Härtung |
| [Sprachen](languages.md) | Sprachumschaltung, eigene Übersetzung beisteuern |
| [FAQ und Fehlerbehebung](faq.md) | Häufige Fragen und Probleme |
| [Entwicklung](development.md) | Eigenen Verbindungstyp schreiben, Wiki pflegen |

Welche Geräte schon an echter Hardware getestet sind, steht in der [Geräteliste](https://github.com/badfrog18/datacollector/blob/main/GERAETE.md).
