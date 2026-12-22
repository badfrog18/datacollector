# Erste Schritte

## 1. Ersten Admin anlegen

Die Oberfläche ist nie ohne Anmeldung erreichbar. Beim ersten Aufruf (`http://<server>:8090`) erscheint die **Ersteinrichtung** und fragt nach dem **Einrichtungscode**. Er steht

* im Log (Unraid: Docker → Datencollector → *Logs*, Zeile `ERSTEINRICHTUNG`; Pi: `journalctl -u datacollector`),
* in der Datei `EINRICHTUNGSCODE.txt` im Datenordner.

Code eingeben, Benutzername und Passwort für den ersten Admin wählen. Das Windows-Fenster ist automatisch angemeldet; dort den ersten Admin im Reiter *Benutzer* anlegen.

Die Sprache der Oberfläche steht oben rechts (und auf der Anmeldeseite), siehe [Sprachen](languages.md).

## 2. Datenbank anlegen

Reiter **Datenbanken → + Neue Datenbank**: Typ wählen, Zugangsdaten eintragen, *Verbindung testen*, *Speichern*. Es können mehrere Datenbanken gleichzeitig beschrieben werden. Details: [Datenbanken](databases.md).

Bei einer Neuinstallation ist bereits eine **Interne Datenbank** (SQLite) angelegt, dann kann dieser Schritt entfallen.

## 3. Verbindung anlegen

**+ Neue Verbindung** → Typ wählen (z. B. *Siemens S7 (S7CommPlus)*, *Modbus TCP*, *Fronius (Solar API)*), Adresse eintragen. Zum Ausprobieren ohne Gerät gibt es den **Simulator**.

* **Abfrageintervall:** wie oft gelesen wird (Sekunden).
* **Measurement / Tabelle:** Name in der Datenbank, Standard ist der Verbindungsname.
* **Tags:** zusätzliche Merkmale, z. B. `standort=keller, anlage=pv`.
* **Schreiben nach:** Datenbanken anhaken. Nichts angehakt = alle aktiven Datenbanken.
* **Schreiben:** *jede Abfrage* oder *nur bei Änderung*, siehe [Schreiben und Puffer](writing.md).

## 4. Variablen wählen

* **Variablen suchen** liest aus, was das Gerät anbietet (SPS-Symboltabelle, Modbus-Gerätevorlage, MQTT-Topics, KNX-Gruppenadressen …). Gewünschte anhaken, *Ausgewählte übernehmen*.
* Oder **+ Variable** und Adresse von Hand eintragen.
* **Faktor / Offset:** gespeichert wird `Wert × Faktor + Offset` (z. B. Faktor `0.001` für Wh → kWh).
* Zählerstände als [Zähler](meters.md) kennzeichnen, dann gibt es Verbrauchsbalken.

## 5. Testen und starten

**Verbindung testen** prüft Schritt für Schritt Adresse, Erreichbarkeit, Port und Protokoll und liest alle Variablen einmal, ohne zu schreiben (siehe [Verbindungstest und Diagnose](diagnostics.md)). Dann **Starten**. Die Liste zeigt jeden Wert live.

### Status einer Verbindung

| Anzeige | Bedeutung |
|---|---|
| **verbunden** | alle Variablen liefern Werte |
| **Warnung** | Verbindung steht, einzelne Variablen liefern keinen Wert (z. B. falsche Adresse). Betroffene Variablen sind rot markiert, der Grund steht unter dem Namen. Die übrigen Werte werden geschrieben. |
| **Fehler** | Gerät nicht erreichbar. Der Collector versucht es automatisch weiter. |
| **gestoppt** | Verbindung ist nicht gestartet |

Oben rechts zeigt das Feld **Datenbanken** den Zustand aller Datenbanken, die Zahl geschriebener Werte und den Pufferstand.

## 6. Ansehen

Reiter **Verlauf**: Variablen anhaken, Zeitraum wählen. Siehe [Verlauf und Ansichten](history.md).
