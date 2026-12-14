# Benachrichtigung

Reiter **Benachrichtigung**: Kanäle anlegen und mit *Testen* prüfen.

| Kanal | Was man braucht |
|---|---|
| E-Mail (SMTP) | Server, Port, Benutzer, Passwort, Absender, Empfänger |
| Pushover | User-Key und App-Token |
| Telegram | Bot-Token (über @BotFather) und Chat-ID |
| ntfy | Server (z. B. `https://ntfy.sh`) und Topic |
| Gotify | Server-URL und App-Token |
| Discord | Webhook-URL |
| Apprise-URL | jede [Apprise-URL](https://github.com/caronc/apprise/wiki) (über 100 Dienste) |

## Wann wird gemeldet?

* Eine **gestartete Verbindung** oder **aktive Datenbank** ist länger als die eingestellte Zeit gestört (Standard 5 min). Kurze Aussetzer, die sich selbst erholen, lösen nichts aus.
* Ein **Puffer** ist über der Warnschwelle.
* Eine **neue Version** ist verfügbar (wenn die Update-Suche an ist).
* Die **automatische Konfig-Sicherung** ist fehlgeschlagen ([Sicherung](backup.md)).
* Ein **Grenzwert-Alarm** kommt oder geht (siehe unten).
* Optional: **Erinnerung** alle x Stunden, solange die Störung anhält, und **Entwarnung**, sobald es wieder läuft.

Die **Sprache der Meldungen** wird im selben Reiter eingestellt, unabhängig von der Sprache der Oberfläche.

## Grenzwert-Alarme

Im selben Reiter unter **Grenzwert-Alarme** Regeln je Variable anlegen (**Neue Regel**, höchstens 200):

| Bedingung | Beispiel |
|---|---|
| *über* / *unter* | Speichertemperatur über 85 °C |
| *gleich* / *ungleich* (Zahl oder Text) | Status ungleich „OK“ |
| *kein neuer Wert seit X min* | Zähler liefert nichts mehr |

* **Hysterese:** der Alarm geht erst, wenn der Wert den Grenzwert um diesen Betrag wieder verlassen hat (verhindert Flattern).
* **Verzögerung:** die Bedingung muss so viele Minuten ununterbrochen anstehen.
* **Zeitfenster** (optional, HH:MM–HH:MM, auch über Mitternacht): z. B. „PV unter 50 W zwischen 10:00 und 16:00 für 30 min“.
* Gemeldet wird über die Kanäle oben beim **Kommen** und – mit *Entwarnung* – beim **Gehen**, dazwischen nur als Erinnerung im eingestellten Abstand.
* Offene Alarme überstehen einen Neustart ohne doppelte Meldung. Gestoppte Verbindungen lösen keinen Grenzwert-Alarm aus, dafür gibt es die Verbindungsüberwachung.
* Die Tabelle zeigt je Regel den Zustand (*ok*, *verzögert*, *Alarm*, *kein Wert*) und den letzten Wert.
* Export/Import enthält die Regeln; die Variablen werden über Verbindungs- und Variablennamen zugeordnet.

Variablen aus [Formeln](connections/formula.md) lassen sich ebenfalls überwachen, z. B. eine Temperaturdifferenz.
