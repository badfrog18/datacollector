# Android-App

Native Android-App (Kotlin, **ohne Google-Dienste**) für Dashboard, Ansichten, Weboberfläche, ein **Homescreen-Widget** und **Alarm-Benachrichtigungen**. Mindestens Android 8 (API 26).

!!! note "Teststand"
    Die App wurde im Emulator und per CI gebaut und geprüft, aber noch nicht auf echten Geräten getestet. Rückmeldungen willkommen.

## Installieren

Die App kommt als APK, nicht über einen Store:

* **Signierte APK:** `Datencollector-Android.apk` (mit `.sha256`) hängt am [GitHub-Release](https://github.com/badfrog18/datacollector/releases) der Version. Herunterladen, Prüfsumme vergleichen, auf dem Handy öffnen und „Installation aus dieser Quelle“ erlauben. Updates mit derselben Signatur lassen sich drüberinstallieren.
* **Debug-APK:** `Datencollector-Android-debug.apk` aus den Build-Artefakten der GitHub Action `android.yml`. Eigene Signatur und Paketname `….debug`, daneben installierbar, aber nur zum Testen. Wer selbst baut, hinterlegt in seinem Fork die Secrets `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` und `ANDROID_KEY_PASSWORD`; ohne sie entsteht keine signierte APK.

## Koppeln

1. In der Weboberfläche unter **Benutzer → API-Tokens** ein Token anlegen. Direkt danach erscheint ein **QR-Code** (`datacollector://pair?url=…&token=…`). Die Adresse im Dialog ist anpassbar (z. B. die LAN-Adresse statt `localhost`); ohne HTTPS steht eine Warnung dabei. Der QR-Code entsteht nur im Browser.
2. In der App **QR-Code scannen**, oder Adresse und Token (`dct_…`) von Hand eingeben.
3. Die App testet die Verbindung und speichert das Token **AES-GCM-verschlüsselt** mit einem Schlüssel im Android Keystore (keine Android-Sicherung). Eine bestehende Kopplung wird erst nach Rückfrage ersetzt. Bei `http://` mit nicht privater Adresse warnt die App.

**Hinweis:** Token und QR-Code werden nur einmal angezeigt. Mit „Fertig, ausblenden“, beim Reiterwechsel oder nach der ersten Benutzung (App gekoppelt) verschwinden sie; bei Bedarf ein neues Token anlegen.

Das Token gilt wie ein Token des Benutzers; „nur lesen“ genügt, am besten das eines Betrachters (sofern keine Alarme gebraucht werden). Ohne HTTPS nur im LAN oder per VPN koppeln. Ein Kopplungslink (`datacollector://pair…`) fragt immer mit der Zieladresse nach. **Betrachter-Tokens** zeigen die für Betrachter freigegebenen Dashboards und Ansichten, **Admin/Bearbeiter** zusätzlich Alarm-Meldungen. Beim Entkoppeln das Token bitte auch in der Weboberfläche widerrufen. Ein ungültig gewordenes Token (widerrufen, abgelaufen, Benutzer gesperrt) meldet die App mit „Kopplung nicht mehr gültig“.

## Dashboard, Ansichten, Weboberfläche

Die App zeigt die Weboberfläche in einer WebView mit den Bereichen *Dashboard*, *Ansichten* und *Weboberfläche*; auch über `http://` im LAN. Die Anmeldung läuft über das Cookie `dc_app` (HttpOnly, nur für den gekoppelten Host); „Abmelden“ ist ausgeblendet. Es gelten die Browser-Regeln (Änderungen nur mit `X-DC` und passendem Origin). Downloads gehen in der App nicht, dafür den Browser benutzen.

## Widget

Das Widget **Datencollector-Werte** zeigt 1–4 Kacheln eines Dashboards mit Einheit. Beim Platzieren Dashboard und Werte wählen. Es zeigt auch den Zustand: *veraltet*, *Fehler*, bei Ausfall den **letzten bekannten Stand** und *offline* bzw. *Token ungültig*. Das Widget nutzt `/api/dashboards/{id}/live`, das auch Betrachter dürfen.

## Alarme

Unter **Einstellungen → Alarme** (nur mit Admin- oder Bearbeiter-Token) fragt die App den Server im Hintergrund (WorkManager, nur mit Netz) ab und meldet neue Grenzwert-Alarme, Anomalien und Störungen (Verbindung, Datenbank, Puffer, Sicherung) über [`GET /api/v1/alarms`](api.md).

* Intervall **15 / 30 / 60 / 180 min**. Android erlaubt höchstens alle 15 min, Energiesparen kann verzögern; *Jetzt prüfen* löst eine Abfrage aus.
* **„Server nicht erreichbar“** meldet die App nach einer einstellbaren Zeit, damit ein Ausfall des Collectors auffällt.
* Benachrichtigungen brauchen die Android-Berechtigung; ohne sie bleiben Alarme aus.

### Sofort-Push mit ntfy

Hintergrundabfragen sind nie sofort. Für sofortige Meldungen ohne Google: die **ntfy**-App installieren (F-Droid oder Play Store), ein schwer zu erratendes Thema abonnieren und im Collector unter [Benachrichtigungen](notifications.md) einen Kanal vom Typ *ntfy* mit demselben Server und Thema anlegen.

## Sicherheit

* Token nur verschlüsselt im Keystore, `allowBackup=false`.
* Android lässt Klartext-HTTP nicht je Nutzer-Host zu, deshalb ist es global erlaubt; die App spricht nur mit dem gekoppelten Host. Außerhalb des eigenen Netzes HTTPS oder VPN verwenden ([Sicherheit](security.md)).
* Das Token hat höchstens die Rechte seines Benutzers und lässt sich jederzeit widerrufen.
