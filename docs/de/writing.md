# Schreiben und Puffer

## Schreiben nur bei Änderung

Standardmäßig wird jeder gelesene Wert geschrieben. In der Verbindung kann **Schreiben: nur bei Änderung** gewählt werden:

* **Totzone:** geschrieben wird erst, wenn sich der Wert um *mehr* als diesen Betrag gegenüber dem zuletzt geschriebenen ändert (z. B. `0.5` für 0,5 °C). `0` = jede Änderung.
* **Spätestens schreiben nach (s):** Pflicht-Schreiben, auch ohne Änderung (Standard 600 s), damit Diagramme keine Lücken haben. `0` = nie.
* Jede Variable kann das überschreiben (z. B. Zählerstände immer, Temperaturen nur bei Änderung). Die Oberfläche zeigt weiterhin jeden gelesenen Wert.

## Abfrageintervall je Variable

Feld **Abfrageintervall (s)** im Variablen-Dialog, leer = wie Verbindung. So wird an einer Verbindung z. B. die Leistung jede Sekunde, der Zählerstand nur stündlich gelesen. Bereich 0,1 s bis 7 Tage.

* Für mehrere Variablen über **Gemeinsam bearbeiten …** (`0` = zurück auf das Verbindungsintervall).
* Die Plugins bekommen je Zyklus nur die fälligen Variablen; Variablen mit gleicher Fälligkeit werden gemeinsam in einer Abfrage gelesen.
* Nach einer Verzögerung (langsames Gerät, Neuverbindung) wird nicht nachgeholt, sondern im Raster weitergezählt. Nach einem Verbindungsausfall werden die Variablen nach dem Neuverbinden sofort gelesen.
* Die Variablenliste zeigt ein eigenes Intervall unter dem Namen. Es steht auch im CSV (Spalte `intervall_s`; fehlt die Spalte, bleibt der Wert unverändert), im Konfigurations-Export und in eigenen Gerätevorlagen (`interval_s`). REST: `interval_s` an den Variablen-Endpunkten; wird es beim Ändern weggelassen, bleibt der gespeicherte Wert.

## Aufzeichnen nur wenn

Feld **Aufzeichnen nur wenn** an Verbindung und Variable (auch in *Gemeinsam bearbeiten*). Die Bedingung nutzt die [Formel-Syntax](connections/formula.md), z. B. `status == "printing"` (Creality-Drucker) oder `[Fronius/PAC] > 50`.

* Ist sie nicht erfüllt oder fehlt ein Wert, wird nicht in die Datenbank geschrieben. Live-Werte, Alarme, Zähler und Anomalie-Erkennung laufen weiter; die Variablenliste zeigt „nicht aufgezeichnet: …“.
* Die Bedingung der Variable ersetzt die der Verbindung (`1` = immer). Leer = immer aufzeichnen.
* Nach einer Pause wird der erste Wert sofort geschrieben, auch bei „nur bei Änderung“.
* CSV-Spalte `bedingung` (fehlt die Spalte, bleibt der Wert unverändert), Gerätevorlagen `write.condition`.

## Faktor und Offset

Gespeichert wird `Rohwert × Faktor + Offset`. Beispiel: Zähler in Wh, gewünscht kWh → Faktor `0.001`. Bei Structs/JSON gilt der Faktor für jedes Zahlenfeld.

> Bis Version 0.21 wurde der Faktor bei Einzelwerten beim Schreiben versehentlich doppelt angewendet (die Anzeige war richtig). Ab 0.22.0 ist das behoben; ältere Daten mit Faktor ≠ 1 sind entsprechend falsch skaliert.

## Einheit je Variable

Feld **Einheit** im Variablen-Dialog (mit Vorschlägen wie W, kWh, °C), in der Massenänderung (`-` = leeren) und als Spalte `einheit` im CSV-Export/-Import. Angezeigt in Variablenliste, Verlauf, Dashboard, Betrachter-Seite, Diagnose, Berichten und Grenzwert-Alarmen (z. B. „PAC = 12 W (Bedingung: < 50 W)“).

* Beim Übernehmen aus *Variablen suchen* wird die Einheit vorbelegt, wo sie bekannt ist: Modbus-Vorlagen, KNX-Datenpunkttyp (auch ETS-Import), Home Assistant, SML/D0, BACnet.
* Zähler übernehmen die Einheit der Variable (früheres eigenes Feld beim Zähler wurde beim Update automatisch übernommen).
* In die Datenbank geht die Einheit nur, wenn gewünscht: SQL-Zeilenformat Spalte `einheit`, InfluxDB Tag `unit` (Option am Ziel, Standard aus), siehe [Datenbanken](databases.md).

## Verbindungsstatus aufzeichnen

Häkchen **Verbindungsstatus aufzeichnen** in der Verbindung, für mehrere gemeinsam über *Mehrere auswählen → Bearbeiten …*. Standard: aus. Der Collector legt dafür die Variable `Verbindungsstatus` an und schreibt sie in dieselben Datenbanken wie die Messwerte:

| Wert | Bedeutung |
|---|---|
| `1` | gelesen |
| `0` | Lesen nicht möglich, auch während der Collector auf das Neuverbinden wartet |
| kein Wert | Verbindung oder Collector lief nicht |

* **Lücke richtig deuten:** Fehlen Messwerte und der Status ist `0`, war das Gerät nicht lesbar. Fehlen Messwerte, der Status ist aber `1`, liegt es nicht an der Verbindung (z. B. Aufzeichnen-Bedingung, einzelne Adresse). Nach einem Datenbankausfall kommen Status und Werte aus dem [Puffer](#puffer-bei-datenbank-ausfall) nach.
* Liefert nur ein Teil der Variablen keinen Wert, bleibt der Status `1`.
* Der Status wird immer geschrieben, unabhängig von *nur bei Änderung* und *Aufzeichnen nur wenn*: die `1` mit jedem erfolgreichen Lesen (höchstens einmal je Sekunde), die `0` im Takt der Verbindung ab Beginn des gescheiterten Versuchs.
* Die Variable lässt sich umbenennen und wie jede andere in [Alarmen](notifications.md#grenzwert-alarme), Dashboard-Kacheln (z. B. Statuslampe), [Formeln](connections/formula.md) und Grafana verwenden. Änderbar sind nur Name, Einheit, Measurement und Tags.
* Ausschalten deaktiviert die Variable nur, damit Alarme und Kacheln erhalten bleiben.
* Der Konfigurations-Export nimmt die Option mit, CSV-Export und Gerätevorlagen nicht.
* Im Verlauf wird bei langen Zeiträumen gemittelt: ein Wert zwischen 0 und 1 bedeutet Ausfälle innerhalb dieses Rasterschritts.

## Puffer bei Datenbank-Ausfall

Fällt eine Datenbank aus, puffert der Collector für genau diese Datenbank und schreibt alles nach, sobald sie wieder erreichbar ist.

* Nach 30 s Ausfall (oder ab 20 000 wartenden Werten) wandert der Puffer auf die Festplatte (`/data/puffer/`, unter Windows im Datenordner) und übersteht einen Neustart.
* Größe je Datenbank im Reiter **Datenbanken → Puffer bei Ausfall**, Standard **3 GB** (≈ 24 Mio. Werte). Beispiel: 100 Variablen im Sekundentakt = 4,3 Mio. Werte in 12 h ≈ 560 MB.
* **Reserve:** Auf dem Datenträger bleibt eine Reserve frei (1 GB, auf kleinen Datenträgern 5 %), weil dort auch die Konfiguration liegt. Reicht der Platz nicht für die eingestellte Größe, werden vorher die ältesten Werte verworfen; Füllstand und Warnung beziehen sich dann auf den tatsächlich verfügbaren Platz. Der Reiter Datenbanken zeigt den freien Platz und einen Hinweis, wenn die eingestellte Größe nicht passt. Unter dem Doppelten der Reserve kommt die Störmeldung „Speicherplatz im Datenordner“.
* **Verkleinern:** Ist der Puffer leer, gibt die Datei ihren Platz wieder frei (30 GB in 4,5 s; auch große leere Dateien älterer Versionen). Beim Nachschreiben schrumpft sie bewusst nicht.
* **Große Anlagen:** Der Start zählt nicht mehr alle Datensätze (200 Mio. Datensätze/30 GB: 0,01 s statt 18 s). Ist der Puffer voll, werden die ältesten Werte in kleinen Schritten verworfen. Lässt sich der Puffer nicht beschreiben, bleiben die Werte im Speicher (bis 200 000 je Datenbank) und werden später erneut gesichert.
* Ist der Puffer voll, werden die ältesten Werte verworfen. Ab dem eingestellten Füllstand (Standard 80 %) kommt eine [Benachrichtigung](notifications.md).
* Lehnt eine SQL-Datenbank einzelne Werte ab (z. B. CHECK-Constraint, zu kurze Spalte in einer selbst angelegten Tabelle), werden nur diese Datensätze verworfen und als „verworfen“ angezeigt; der Rest wird geschrieben. Lässt sich aus einem Stapel gar nichts schreiben (z. B. Pflichtspalte ohne Standardwert), wird nichts verworfen: Die Daten bleiben im Puffer, und der Fehler wird angezeigt. NaN und ±unendlich werden nicht geschrieben.

## Massenänderungen und CSV

* **Mehrere Verbindungen:** *Mehrere auswählen* → Verbindungen anhaken → **Starten**, **Stoppen**, **Löschen** oder **Bearbeiten …** (Intervall, Measurement, Tags, Schreibmodus, Ziel-Datenbanken). Nur ausgefüllte Felder werden geändert.
* **Mehrere Variablen:** links anhaken → **Aktivieren**, **Deaktivieren**, **Löschen** oder **Gemeinsam bearbeiten …** (Faktor, Offset, Measurement, Tags, Schreibmodus, Abfrageintervall, Aufzeichnen-Bedingung, Datentyp …).
* **CSV exportieren / importieren:** Variablenliste als CSV (`;`, öffnet in Excel). Vorhandene Namen werden aktualisiert, neue angelegt. Spalten: `name`, `enabled`, `scale`, `offset`, `measurement`, `tags`, `schreiben`, `totzone`, `spaetestens_s`, `einheit`, `intervall_s`, `bedingung` und die Parameter des Verbindungstyps. So lassen sich Variablen auch zwischen Verbindungen kopieren.
* Vor Texten, die ein Tabellenprogramm als Formel ausführen würde, setzt der Export ein Hochkomma; der Import entfernt es wieder. Eigene Skripte, die das CSV lesen, müssen das beachten.

## Sicherung

Reiter **Sicherung**: *Export* speichert die ganze Konfiguration als JSON (ohne Passwörter, Tokens und HTTP-Header), *Import* liest sie wieder ein (z. B. vom Docker-Container ins Windows-Programm). Passwörter danach neu eintragen.
