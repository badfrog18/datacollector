# Benutzer und Anmeldung

Gilt für alle Versionen. Die Oberfläche ist **nie ohne Anmeldung** erreichbar; der erste Admin wird mit dem Einrichtungscode angelegt ([Erste Schritte](getting-started.md)).

| Rolle | darf |
|---|---|
| **Admin** | alles: Verbindungen, Variablen, Datenbanken, Benachrichtigung, Sicherung, Benutzer, Domänen-Anmeldung |
| **Bearbeiter** | Verbindungen, Variablen, Verlauf, Ansichten, Dashboards, Berichte herunterladen (keine Datenbanken, Benachrichtigung, Sicherung, Benutzer, SQL-Quellen) |
| **Betrachter** | nur freigegebene Ansichten unter `/ansicht` und freigegebene Dashboards, Zeitraum frei wählbar; kein API-Zugriff (nur ein Token für die [Android-App](android.md)) |

* Reiter **Benutzer**: anlegen, sperren, Passwort zurücksetzen, Rolle ändern. Jeder kann sein Passwort ändern (mind. 8 Zeichen). Passwörter nur als Hash (PBKDF2-HMAC-SHA256, 600.000 Runden; ältere Hashes werden bei der nächsten Anmeldung automatisch umgestellt).
* Nach 5 Fehlversuchen ist der Benutzername 5 Minuten gesperrt (20 Fehlversuche je IP), auf der Anmeldeseite und bei HTTP-Basic gemeinsam. `DOMÄNE\benutzer` und `benutzer@domäne` zählen wie `benutzer`; eine erfolgreiche Anmeldung hebt die IP-Sperre nicht auf. Der Notfall-Admin ist von der Sperre je Benutzername ausgenommen (die je IP gilt), damit ihn niemand aussperren kann. Sitzungen laufen nach 12 h ohne Nutzung ab (`SESSION_HOURS`).
* **Änderungsprotokoll:** Anmeldungen, Fehlversuche und jede Änderung mit Benutzer und Zeit (Standard: letzte 5000 Einträge, [einstellbar](diagnostics.md#aufbewahrung-der-logs)). Angezeigt werden die letzten 300; **XML exportieren** und **TXT exportieren** liefern alle gespeicherten (nur Admin, für Skripte mit Admin-Token `GET /api/audit/export?format=xml` oder `txt`). REST-API v1 und MCP geben das Änderungsprotokoll nicht aus.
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
* Ein **Dienstkonto** ist nur nötig, wenn normale Benutzer das Verzeichnis nicht lesen dürfen, bei OpenLDAP – und für die **Neuprüfung** (siehe unten).

### Sitzungen und Neuprüfung

Ohne Zusatzmaßnahmen behielte ein in der Domäne gesperrter Benutzer seine Sitzung und seine API-Tokens. Deshalb gibt es drei Einstellungen in derselben Karte:

| Einstellung | Standard | Wirkung |
|---|---|---|
| **Sitzung höchstens (h)** | 12 | Domänenbenutzer müssen sich nach dieser Zeit neu anmelden, auch bei laufender Nutzung. 0 = nur gleitende Sitzung. Lokale Benutzer sind nicht betroffen. |
| **Neuprüfung alle (min)** | 15 | Der Collector prüft mit dem Dienstkonto jeden Domänenbenutzer mit Sitzung oder API-Token: Konto nicht mehr vorhanden, deaktiviert, abgelaufen (`accountExpires`) oder in keiner eingetragenen Gruppe mehr → Sitzungen enden, Tokens gelten nicht mehr (Benutzerliste: *gesperrt (Domäne)* mit Grund). 0 = aus. |
| **Kulanzzeit bei Ausfall (h)** | 24 | Domäne nicht erreichbar: nichts wird geändert, Sitzungen und Tokens gelten noch so lange ab der letzten erfolgreichen Prüfung, danach sind sie gesperrt, bis die Domäne wieder antwortet. |

* Kommt das Konto zurück, gibt die nächste Prüfung oder Anmeldung den Zugang wieder frei; Tokens müssen nicht neu angelegt werden. Ändert sich die Rolle aus den Gruppen, gilt sie sofort. Wurde das Passwort in der Domäne nach Sitzungsbeginn geändert oder vom Domänen-Admin zurückgesetzt („muss Passwort ändern“, `pwdLastSet` = 0), enden die Sitzungen (Tokens bleiben).
* Die Neuprüfung sucht mit dem Namen der letzten Anmeldung (Spalte `users.ad_login`, wird beim Start angelegt; Benutzer aus v0.25.0 bekommen ihn bei der nächsten Anmeldung). Ein eigener Benutzerfilter auf ein anderes Attribut (z. B. `mail`) funktioniert dadurch auch bei der Neuprüfung. Nach dem Wiederherstellen einer Sicherung läuft sofort eine Neuprüfung.
* **Ohne Dienstkonto** ist keine Neuprüfung möglich (der Collector kennt das Benutzerpasswort nicht); die Karte weist darauf hin, nur die absolute Sitzungsdauer greift. Ist die Domänen-Anmeldung abgeschaltet, gelten Sitzungen und Tokens von Domänenbenutzern nicht mehr.
* Lokale Benutzer und der Notfall-Admin (`WEBUI_PASSWORD`) sind nie betroffen.
* Gesperrte und abgelaufene Konten werden auch in OpenLDAP, 389 DS und FreeIPA erkannt. Wird ein Kontoname neu vergeben, übernimmt die neue Person keine API-Tokens und Sitzungen der alten.
* **Jetzt prüfen** startet die Prüfung sofort und zeigt den Stand (letzte Prüfung, gesperrte Benutzer). Sperren, Freigeben, Rollenwechsel, beendete Sitzungen sowie Ausfall und Wiederkehr der Domäne stehen im Änderungsprotokoll (Benutzer *Domäne*), ein Ausfall nur einmal je Störung. Die Anmeldung lehnt auch abgelaufene Domänenkonten ab.

## Notfall-Zugang und Passwort vergessen

* `WEBUI_USER`/`WEBUI_PASSWORD` (Unraid-Vorlage, Compose, `/etc/default/datacollector`) funktionieren immer als Admin. Leer lassen, wenn nicht gebraucht.
* Ein geändertes `WEBUI_PASSWORD` ersetzt beim nächsten Start das alte, ein entferntes macht es ungültig. Ein in der Oberfläche selbst gesetztes Passwort bleibt; das alte bleibt auch, solange es keinen anderen Admin gibt (Warnung im Log).
* Docker: `docker exec datacollector python -m app.auth set-password <benutzer> <neues-passwort>`
* Raspberry Pi: `sudo -u datacollector env COLLECTOR_DB=/var/lib/datacollector/collector.db /opt/datacollector/venv/bin/python -m app.auth set-password <benutzer> <neues-passwort>` (im Ordner `/opt/datacollector`)
* Windows: `Datencollector.exe --set-password <benutzer> <neues-passwort>` (beim Dienst als Administrator)
