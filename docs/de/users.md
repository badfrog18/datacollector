# Benutzer und Anmeldung

Gilt für alle Versionen. Die Oberfläche ist **nie ohne Anmeldung** erreichbar; der erste Admin wird mit dem Einrichtungscode angelegt ([Erste Schritte](getting-started.md)).

| Rolle | darf |
|---|---|
| **Admin** | alles: Verbindungen, Variablen, Datenbanken, Benachrichtigung, Sicherung, Benutzer, Domänen-Anmeldung |
| **Bearbeiter** | Verbindungen, Variablen, Verlauf, Ansichten, Dashboards, Berichte herunterladen (keine Datenbanken, Benachrichtigung, Sicherung, Benutzer, SQL-Quellen) |
| **Betrachter** | nur freigegebene Ansichten unter `/ansicht` und freigegebene Dashboards, Zeitraum frei wählbar; kein API-Zugriff |

* Reiter **Benutzer**: anlegen, sperren, Passwort zurücksetzen, Rolle ändern. Jeder kann sein Passwort ändern (mind. 8 Zeichen). Passwörter nur als Hash (PBKDF2).
* Nach 5 Fehlversuchen ist der Benutzername 5 Minuten gesperrt (20 Fehlversuche je IP). Sitzungen laufen nach 12 h ohne Nutzung ab (`SESSION_HOURS`).
* **Änderungsprotokoll:** Anmeldungen, Fehlversuche und jede Änderung mit Benutzer und Zeit (letzte 5000 Einträge).
* Der letzte aktive Admin kann nicht gelöscht, gesperrt oder herabgestuft werden.
* **API-Tokens** für Skripte, n8n und KI-Assistenten legt der Admin unter **Benutzer → API-Tokens** an, siehe [REST-API und Tokens](api.md).
* Skripte können die API mit HTTP-Basic (`-u benutzer:passwort`) aufrufen; im Browser gilt nur die Anmeldeseite.

## Anmeldung mit Domänenkonto (Active Directory)

Reiter **Benutzer → Anmeldung mit Domänenkonto**:

* **Domänencontroller** (z. B. `dc01.firma.local`), **Verschlüsselung** LDAPS (636) oder STARTTLS (389), **Domäne** `firma.local`, **Basis-DN** `DC=firma,DC=local`.
* **AD-Gruppen** für Admin, Bearbeiter und Betrachter (Name oder DN, verschachtelte Gruppen zählen mit). Wer in keiner Gruppe ist, kommt nicht hinein – außer unter *Ohne passende Gruppe* ist eine Rolle gewählt. Gesperrte AD-Konten werden abgewiesen.
* **Anmeldung testen** zeigt Rolle und Gruppen eines Benutzers.
* Anmeldung mit `benutzer`, `FIRMA\benutzer` oder `benutzer@firma.local`. Domänenbenutzer erscheinen nach der ersten Anmeldung in der Liste (Herkunft *Domäne*); die Rolle kommt bei jeder Anmeldung aus den Gruppen.
* Lokale Benutzer funktionieren weiter (z. B. als Rückfall, wenn die Domäne nicht erreichbar ist).

## Notfall-Zugang und Passwort vergessen

* `WEBUI_USER`/`WEBUI_PASSWORD` (Unraid-Vorlage, Compose, `/etc/default/datacollector`) funktionieren immer als Admin. Leer lassen, wenn nicht gebraucht.
* Docker: `docker exec datacollector python -m app.auth set-password <benutzer> <neues-passwort>`
* Raspberry Pi: `sudo -u datacollector env COLLECTOR_DB=/var/lib/datacollector/collector.db /opt/datacollector/venv/bin/python -m app.auth set-password <benutzer> <neues-passwort>` (im Ordner `/opt/datacollector`)
* Windows: `Datencollector.exe --set-password <benutzer> <neues-passwort>` (beim Dienst als Administrator)
