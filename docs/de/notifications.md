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
* Eine **Datenbank ist fast voll** (einstellbarer Füllstand im Reiter Benachrichtigung, Standard 90 %, 0 = aus), mit Schätzung und Entwarnung. Gilt bei fester Grenze: SQL Server und freier Speicher bei der internen Datenbank; deren eingestellte Höchstgröße meldet nicht, weil dort planmäßig die ältesten Werte gelöscht werden.
* **Speicherplatz im Datenordner** ist knapp (weniger als das Doppelte der Puffer-Reserve).
* Eine **neue Version** ist verfügbar (wenn die Update-Suche an ist).
* Die **automatische Konfig-Sicherung** ist fehlgeschlagen ([Sicherung](backup.md)).
* Ein **Grenzwert-Alarm** oder eine **Anomalie** kommt oder geht (siehe unten).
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
* Anlegen und ändern können nur Admins, auch über [MCP](mcp.md) mit `save_alarm` (Schreib-Token).

Variablen aus [Formeln](connections/formula.md) lassen sich ebenfalls überwachen, z. B. eine Temperaturdifferenz.

## Anomalie-Erkennung

Grenzwerte passen nicht, wenn „normal“ von Uhrzeit und Wochentag abhängt (Verbrauch nachts, PV-Ertrag, Wärmepumpe). Unter **Anomalie-Erkennung** (im selben Reiter, **Neue Regel**, höchstens 50, jede Regel opt-in) lernt der Collector je Variable ein **Tagesprofil** und meldet ungewöhnliche Verläufe über die Kanäle oben. Ohne KI- oder ML-Bibliotheken: je Zeitraster werden Median und Streuung (MAD) der letzten Tage berechnet, das Profil folgt so den Jahreszeiten.

| Art | misst | Beispiel |
|---|---|---|
| **Verlauf** | Mittelwert je Raster (15, 30 oder 60 min) | Grundlast nachts viel zu hoch |
| **Schaltspiele** | Einschaltvorgänge je Raster (60, 120 oder 240 min); „ein“ = Wert über der *Einschaltschwelle* (Bool: wahr) | Wärmepumpe taktet |

* **Profil:** jeder Tag gleich, Werktag/Wochenende oder je Wochentag. Feiertage zählen als Werktag.
* **Bezugsvariable** (nur *Verlauf*, optional): gelernt wird Wert ÷ Bezug, z. B. PV-Leistung ÷ Einstrahlung oder String A ÷ String B. Trübe Tage lösen so keinen Alarm aus. Raster, in denen der Bezug unter *Bezug mindestens* liegt (z. B. nachts), zählen nicht.
* **Melden bei:** zu hoch, zu niedrig oder beides. **Empfindlichkeit:** Schwelle als Vielfaches der üblichen Streuung (niedrig 6, normal 4, hoch 3). **Mindestabweichung:** automatisch oder fester Wert; kleinere Abweichungen meldet die Regel nie.
* **Raster in Folge** (Standard 2): so viele auffällige Raster hintereinander, bevor gemeldet wird. **Entwarnung** erst, wenn der Wert unter 75 % der Schwelle liegt; Erinnerungen im Abstand der allgemeinen Einstellung. Optionales **Zeitfenster** wie bei Grenzwerten (gelernt wird trotzdem rund um die Uhr).
* **Lerntage** (Standard 28, 7–120): ältere Werte werden vergessen. **Mindestanzahl je Raster** (Standard 5): so viele Tage (bei „je Wochentag“ Wochen) braucht jedes Raster, bevor die Regel meldet. In der **Lernphase** meldet sie nichts, der Lernstand steht in der Liste.
* Raster mit zu wenig Werten (Verbindung gestoppt, Lücke) zählen weder für die Meldung noch fürs Lernen.
* **Profil-Ansicht** je Regel: üblicher Wert und Bereich ohne Meldung je Raster, dazu die heutigen Raster (auffällige rot).
* **Aus Datenbank anlernen** (InfluxDB oder SQL mit Verlauf) ersetzt das Profil durch die letzten Lerntage; die Regel ist danach sofort scharf. Schaltspiele werden dabei aus Minutenwerten gezählt, kürzere Takte gehen verloren. **Neu lernen** verwirft das Profil.
* Ändern sich Variable, Art, Bezug, Einschaltschwelle, Raster oder Profil, beginnt die Lernphase automatisch neu.
* Gelerntes Profil und offene Meldungen überstehen Neustarts. Export/Import enthält die Regeln (Variablen über Namen), das gelernte Profil nicht.
* Nur Admins. Über [MCP](mcp.md) lesen `get_anomalies` und schreiben `save_anomaly` und `learn_anomaly` (Schreib-Token eines Admins).
