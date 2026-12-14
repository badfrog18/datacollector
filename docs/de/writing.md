# Schreiben und Puffer

## Schreiben nur bei Änderung

Standardmäßig wird jeder gelesene Wert geschrieben. In der Verbindung kann **Schreiben: nur bei Änderung** gewählt werden:

* **Totzone:** geschrieben wird erst, wenn sich der Wert um *mehr* als diesen Betrag gegenüber dem zuletzt geschriebenen ändert (z. B. `0.5` für 0,5 °C). `0` = jede Änderung.
* **Spätestens schreiben nach (s):** Pflicht-Schreiben, auch ohne Änderung (Standard 600 s), damit Diagramme keine Lücken haben. `0` = nie.
* Jede Variable kann das überschreiben (z. B. Zählerstände immer, Temperaturen nur bei Änderung). Die Oberfläche zeigt weiterhin jeden gelesenen Wert.

## Faktor und Offset

Gespeichert wird `Rohwert × Faktor + Offset`. Beispiel: Zähler in Wh, gewünscht kWh → Faktor `0.001`. Bei Structs/JSON gilt der Faktor für jedes Zahlenfeld.

> Bis Version 0.21 wurde der Faktor bei Einzelwerten beim Schreiben versehentlich doppelt angewendet (die Anzeige war richtig). Ab 0.22.0 ist das behoben; ältere Daten mit Faktor ≠ 1 sind entsprechend falsch skaliert.

## Einheit je Variable

Feld **Einheit** im Variablen-Dialog (mit Vorschlägen wie W, kWh, °C), in der Massenänderung (`-` = leeren) und als Spalte `einheit` im CSV-Export/-Import. Angezeigt in Variablenliste, Verlauf, Dashboard, Betrachter-Seite, Diagnose, Berichten und Grenzwert-Alarmen (z. B. „PAC = 12 W (Bedingung: < 50 W)“).

* Beim Übernehmen aus *Variablen suchen* wird die Einheit vorbelegt, wo sie bekannt ist: Modbus-Vorlagen, KNX-Datenpunkttyp (auch ETS-Import), Home Assistant, SML/D0, BACnet.
* Zähler übernehmen die Einheit der Variable (früheres eigenes Feld beim Zähler wurde beim Update automatisch übernommen).
* In die Datenbank geht die Einheit nur, wenn gewünscht: SQL-Zeilenformat Spalte `einheit`, InfluxDB Tag `unit` (Option am Ziel, Standard aus), siehe [Datenbanken](databases.md).

## Puffer bei Datenbank-Ausfall

Fällt eine Datenbank aus, puffert der Collector für genau diese Datenbank und schreibt alles nach, sobald sie wieder erreichbar ist.

* Nach 30 s Ausfall (oder ab 20 000 wartenden Werten) wandert der Puffer auf die Festplatte (`/data/puffer/`, unter Windows im Datenordner) und übersteht einen Neustart.
* Größe je Datenbank im Reiter **Datenbanken → Puffer bei Ausfall**, Standard **3 GB** (≈ 24 Mio. Werte). Beispiel: 100 Variablen im Sekundentakt = 4,3 Mio. Werte in 12 h ≈ 560 MB.
* Ist der Puffer voll, werden die ältesten Werte verworfen. Ab dem eingestellten Füllstand (Standard 80 %) kommt eine [Benachrichtigung](notifications.md).

## Massenänderungen und CSV

* **Mehrere Verbindungen:** *Mehrere auswählen* → Verbindungen anhaken → **Starten**, **Stoppen**, **Löschen** oder **Bearbeiten …** (Intervall, Measurement, Tags, Schreibmodus, Ziel-Datenbanken). Nur ausgefüllte Felder werden geändert.
* **Mehrere Variablen:** links anhaken → **Aktivieren**, **Deaktivieren**, **Löschen** oder **Gemeinsam bearbeiten …** (Faktor, Offset, Measurement, Tags, Schreibmodus, Datentyp …).
* **CSV exportieren / importieren:** Variablenliste als CSV (`;`, öffnet in Excel). Vorhandene Namen werden aktualisiert, neue angelegt. Spalten: `name`, `enabled`, `scale`, `offset`, `measurement`, `tags`, `schreiben`, `totzone`, `spaetestens_s`, `einheit` und die Parameter des Verbindungstyps. So lassen sich Variablen auch zwischen Verbindungen kopieren.

## Sicherung

Reiter **Sicherung**: *Export* speichert die ganze Konfiguration als JSON (ohne Passwörter, Tokens und HTTP-Header), *Import* liest sie wieder ein (z. B. vom Docker-Container ins Windows-Programm). Passwörter danach neu eintragen.
