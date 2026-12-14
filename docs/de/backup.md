# Konfig-Sicherung

Reiter **Sicherung** (nur Admin). Gesichert wird die komplette Konfiguration (`collector.db`): Verbindungen, Variablen, Datenbanken, Benutzer, Ansichten, Benachrichtigung und Alarme. Die Messwerte selbst liegen in den Datenbanken und sind nicht enthalten.

## Automatisch

* Täglich zur eingestellten **Stunde** (Standard 3 Uhr) eine konsistente Kopie, auch im laufenden Betrieb.
* Aufbewahrt werden die letzten **N** automatischen Sicherungen (Standard 14). Manuelle, hochgeladene und die Sicherung vor einer Wiederherstellung bleiben, bis man sie löscht.
* Schlägt die automatische Sicherung fehl (z. B. Platte voll), meldet das die [Benachrichtigung](notifications.md).

## Speicherort

Standard: `<Datenordner>/backups`. Mit der Umgebungsvariable `BACKUP_DIR` ein anderer Ordner, z. B. eine eigene Unraid-Freigabe:

* **Unraid:** in der Vorlage unter *Show more settings* den **Backup folder** auf z. B. `/mnt/user/backup/datacollector` stellen (`BACKUP_DIR` bleibt `/backups`).
* **Docker:** `-v /pfad/backups:/backups -e BACKUP_DIR=/backups`.

Der Container legt den Ordner an und gibt ihn `PUID`/`PGID`.

## Liste

**Jetzt sichern**, **Herunterladen**, **Hochladen** (Sicherung von einem anderen Rechner), **Wiederherstellen** und **Löschen**. Herunterladen und Wiederherstellen stehen im Änderungsprotokoll.

## Wiederherstellen

1. Der aktuelle Stand wird vorher automatisch gesichert („vor-wiederherstellung-…“).
2. Die Datei wird geprüft: SQLite, unbeschädigt, Tabellen des Datencollectors, keine fremden Trigger/Views, nicht von einer neueren Version.
3. Alle Verbindungen starten neu, alle Benutzer müssen sich neu anmelden.
4. Änderungsprotokoll und Zählerstände bleiben auf dem aktuellen Stand.

!!! warning "Vertraulich"
    Sicherungen enthalten Passwörter und Tokens der Verbindungen und Datenbanken sowie die Passwort-Hashes der Benutzer, damit nach dem Wiederherstellen nichts neu einzugeben ist. Angemeldete Sitzungen werden entfernt. Dateien sind nur für den Collector lesbar (0600/0700) – den Sicherungsordner bzw. die Freigabe ebenso schützen.

Unterschied zu **Export/Import**: der Export enthält nur Verbindungen, Variablen, Ansichten und Alarmregeln, ohne Passwörter – gedacht zum Übertragen auf eine andere Installation.
