# Konfig-Sicherung

Reiter **Sicherung** (nur Admin). Gesichert wird die komplette Konfiguration (`collector.db`): Verbindungen, Variablen, Datenbanken, Benutzer, API-Tokens, Ansichten, Dashboards, Berichte, Gerätevorlagen, Benachrichtigung und Alarme. Die Messwerte selbst liegen in den Datenbanken und sind nicht enthalten, ebenso wenig das [Log der Fehler und Warnungen](diagnostics.md#fehler-und-warnungen) (`log.db`). Das Änderungsprotokoll ist enthalten; eine längere [Aufbewahrung](diagnostics.md#aufbewahrung-der-logs) vergrößert die Sicherung.

## Automatisch

* Täglich zur eingestellten **Stunde** (Standard 3 Uhr) eine konsistente Kopie, auch im laufenden Betrieb.
* Aufbewahrt werden die letzten **N** automatischen Sicherungen (Standard 14). Manuelle, hochgeladene und die Sicherung vor einer Wiederherstellung bleiben, bis man sie löscht.
* Schlägt die automatische Sicherung fehl (z. B. Platte voll), meldet das die [Benachrichtigung](notifications.md).

## Speicherort

Standard: `<Datenordner>/backups`. Mit der Umgebungsvariable `BACKUP_DIR` ein anderer Ordner, z. B. eine eigene Unraid-Freigabe:

* **Unraid:** in der Vorlage unter *Show more settings* den **Backup folder** auf z. B. `/mnt/user/backup/datacollector` stellen (`BACKUP_DIR` bleibt `/backups`).
* **Docker:** `-v /pfad/backups:/backups -e BACKUP_DIR=/backups`.

Der Container legt den Ordner an und gibt ihn `PUID`/`PGID`.

## Zusätzliches Sicherungsziel (SMB, S3, WebDAV)

Unten im Reiter **Sicherung** (nur Admin): jede Sicherung wird zusätzlich kopiert auf

| Art | Beispiele | Wichtige Felder |
|---|---|---|
| **SMB-Freigabe** | Windows-Server, NAS | Server, Freigabe, Unterordner, Benutzer (`DOMÄNE\benutzer`), Port 445, optional *SMB-Verschlüsselung erzwingen (SMB 3)*. Verlangt die Sitzung Signierung oder Verschlüsselung, muss der Server so antworten |
| **S3-kompatibel** | AWS, MinIO, Backblaze B2, Wasabi | Endpunkt-URL, Region, Bucket (muss existieren), Ordner im Bucket, Access/Secret Key |
| **WebDAV** | Nextcloud, ownCloud, NAS | Ordner-URL (Nextcloud: `https://cloud.example.com/remote.php/dav/files/BENUTZER/Backups`), Benutzer, App-Passwort |

* **Abgleich** statt Einzelkopie: was am Ziel fehlt, wird nachgeholt (auch nach dem Start und nach Ausfällen). Hochgeladene Sicherungen werden nicht übertragen.
* Am Ziel bleiben die letzten **N** automatischen Sicherungen (Standard 30); manuelle bleiben, bis man sie dort löscht.
* **Verschlüsselung** (Standard an): vor dem Hochladen als AES-256-Zip (`*.db.zip`, mit 7-Zip zu öffnen). Passphrase mindestens 12 Zeichen, aus der Oberfläche oder der Umgebungsvariable **`BACKUP_PASSPHRASE`** (hat Vorrang). Sie wird nie protokolliert und nie an die Oberfläche zurückgegeben. **Gut aufbewahren** – ohne Passphrase lässt sich die Sicherung nicht wiederherstellen.
* **Ziel testen** (Ordner anlegen, Testdatei schreiben, auflisten, löschen – mit den Werten aus dem Formular) und **Jetzt übertragen**.
* Zeitüberschreitung 10 s Verbindungsaufbau / 30 s je Anfrage; Wiederholung nach 1, 5 und 15 min, dann stündlich. Fehler erscheinen in der Diagnose und werden über die [Benachrichtigung](notifications.md) gemeldet. Passwörter, Schlüssel und Passphrase werden aus Fehlermeldungen entfernt; gespeicherte Passwörter bleiben maskiert und werden bei geänderter Adresse nicht wiederverwendet.

Verschlüsselte Sicherungen (`.db.zip`) lassen sich über **Hochladen** wieder einspielen; die Passphrase wird abgefragt (leer = gespeicherte).

## Liste

**Jetzt sichern**, **Herunterladen**, **Hochladen** (Sicherung von einem anderen Rechner), **Wiederherstellen** und **Löschen**. Herunterladen und Wiederherstellen stehen im Änderungsprotokoll.

## Wiederherstellen

1. Der aktuelle Stand wird vorher automatisch gesichert („vor-wiederherstellung-…“).
2. Die Datei wird geprüft: SQLite, unbeschädigt, Tabellen des Datencollectors, keine fremden Trigger/Views, nicht von einer neueren Version.
3. Alle Verbindungen starten neu, alle Benutzer müssen sich neu anmelden.
4. Änderungsprotokoll und Zählerstände bleiben auf dem aktuellen Stand.

!!! warning "Vertraulich"
    Sicherungen enthalten Passwörter und Tokens der Verbindungen und Datenbanken sowie die Passwort-Hashes der Benutzer, damit nach dem Wiederherstellen nichts neu einzugeben ist. Angemeldete Sitzungen werden entfernt. Dateien sind nur für den Collector lesbar (0600/0700) – den Sicherungsordner bzw. die Freigabe ebenso schützen.

Unterschied zu **Export/Import**: der Export enthält nur Verbindungen, Variablen, Ansichten, Dashboards, Berichte und Alarmregeln, ohne Passwörter – gedacht zum Übertragen auf eine andere Installation.

## Hinweis: WAL-Modus

`collector.db` läuft im WAL-Modus; im Betrieb liegen daneben `collector.db-wal` und `collector.db-shm`. Die Datei **nicht im laufenden Betrieb von Hand kopieren** (die Kopie kann Änderungen aus der `-wal`-Datei vermissen): Collector vorher stoppen oder die eingebaute Sicherung nutzen, sie ist immer eine einzelne, konsistente Datei. Eine doch von Hand kopierte `collector.db` lässt sich trotzdem hochladen und wiederherstellen (WAL-Reste werden entfernt). Geht WAL nicht (z. B. Netzlaufwerk), bleibt der bisherige Modus, ein Hinweis steht im Log.
