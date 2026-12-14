# Sicherheit

* **Anmeldung immer aktiv**, Rollen werden bei jedem Aufruf im Server geprüft ([Benutzer](users.md)).
* **Passwörter und Tokens** von Geräten und Datenbanken zeigt die Oberfläche nie an. Ändert sich Adresse, Port oder Verschlüsselung einer Verbindung, muss das Passwort neu eingegeben werden – so kann niemand eine Verbindung auf einen eigenen Rechner umbiegen und sich das Passwort schicken lassen.
* **Export** enthält keine Passwörter, Tokens und HTTP-Header.
* **Konfig-Sicherungen** enthalten dagegen Passwörter/Tokens und Passwort-Hashes (ohne Sitzungen), damit das Wiederherstellen vollständig ist. Nur Admins können sie herunterladen, hochladen und einspielen; Dateien sind 0600, der Ordner 0700. Hochgeladene Dateien werden vor dem Einspielen geprüft (SQLite, Integrität, Tabellen, keine Trigger/Views, Version). Siehe [Konfig-Sicherung](backup.md).
* **Formeln** werden mit einem eigenen Parser ausgewertet, nie mit `eval` – über eine Formel lässt sich kein Code ausführen.
* **Verbindungstest/Diagnose:** nur Admin und Bearbeiter; Ping läuft ohne Shell und nur mit geprüfter IP-Adresse, Passwörter in Fehlermeldungen werden maskiert.
* **CSRF-Schutz** (eigener Kopf + Origin-Prüfung), Sicherheits-Header (CSP, `X-Frame-Options`), optional `ALLOWED_HOSTS`.
* **HTTPS:** Docker/Pi mit `HTTPS=1` (selbstsigniertes Zertifikat in `<Datenordner>/tls/`, Fingerprint im Log) oder eigenes Zertifikat mit `TLS_CERT`/`TLS_KEY`. Windows: Häkchen *HTTPS* beim Web-Zugang. Für Zugriff aus dem Internet einen Reverse-Proxy (z. B. Nginx Proxy Manager, SWAG) davorschalten.
* **Docker** läuft als `PUID`/`PGID` (Standard 99/100), nicht als root. Durchgereichte USB-Geräte bekommen automatisch die nötige Gruppe.
* **Dateirechte:** Konfiguration und Puffer nur für den Collector lesbar. Der Windows-Dienst setzt seinen Datenordner auf *nur SYSTEM und Administratoren*.
* **Windows-Dienstkonto:** am besten gMSA oder eigenes Dienstkonto mit minimalen Rechten; Passwort nicht auf der Kommandozeile angeben.
* **TLS-Prüfung:** HTTP-Quellen prüfen Zertifikate; S7CommPlus merkt sich das SPS-Zertifikat; PostgreSQL mit `verify-full`; MQTT und LDAP mit eigener CA.
* **SQL als Quelle:** nur Leseabfragen, nur Admins, Benutzer mit Leserechten verwenden.
* **KNX:** es wird nie auf den Bus geschrieben. ETS-Dateien werden nur gelesen, nicht gespeichert.
* **Sprachdateien** sind reine Daten und werden nie als HTML eingesetzt.
* Abhängigkeiten prüft Dependabot wöchentlich; GitHub Actions sind auf feste Commit-SHAs gepinnt.

Sicherheitslücken bitte als GitHub-Issue ohne Details melden.
