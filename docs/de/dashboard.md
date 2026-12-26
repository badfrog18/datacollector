# Dashboard und App (PWA)

Seite **`/dashboard`** (Reiter **Dashboard** in Einstellungen und Verlauf): frei anordenbare Kacheln mit aktuellen Werten, auch auf dem Handy.

## Kacheln

| Typ | Zeigt |
|---|---|
| **Wert** | großer Wert mit Einheit und Zeitstempel |
| **Anzeige** | Halbkreis-Gauge mit Min/Max |
| **Verlaufslinie** | Sparkline über 15 min bis 7 Tage aus der gewählten Datenbank |
| **Energiefluss** | PV, Netz, Batterie (mit Ladestand), Haus und Wallbox mit Pfeilen in Flussrichtung; Vorzeichen je Wert umkehrbar, Hausverbrauch ohne eigene Variable aus der Bilanz |
| **Verbrauchsbalken** | je Stunde, Tag, Woche, Monat oder Jahr, 1–60 Balken, Skala automatisch oder fest, optional mit dem gleich langen Zeitraum davor (Zähler: Verbrauch, sonst Mittelwert) |
| **Mehrere Kurven** | bis zu 6 Variablen in einem Diagramm mit Legende und aktuellem Wert |
| **Zustands-Zeitleiste** | bis zu 8 Zeilen über 15 min bis 30 Tage mit Laufzeit und Anzahl der Starts, Schaltschwelle einstellbar. Bei Schalten innerhalb eines Rasters (Zeitraum/480, höchstens 5 min) ist die Laufzeit anteilig (≈) und die Startzahl eine Mindestzahl (≥); fehlende Werte bleiben schraffiert |
| **Heatmap** | Mittel je Wochentag und Stunde über 1–12 Wochen |
| **Füllstand**, **Statuslampe** | Füllstandsbalken; Lampe mit einstellbaren Farben, Texten und Umkehrung |
| **Offene Alarme** | nur Variablen des Dashboards oder alle; Betrachter sehen bei Störungen keine Fehlertexte |
| **Anlagenbild mit Werten** | eigenes Bild (PNG, JPEG, WebP, GIF, SVG, max. 2 MB je Bild, 20 Bilder, zusammen höchstens 20 MB) mit per Tippen platzierten Werten |

* Je Kachel: Titel, Breite 1–4, Höhe 1–3, Nachkommastellen, Warngrenzen *unter*/*über* (Kachel wird farbig; bei Anzeige und Verlaufslinie zusätzlich als Marke bzw. Fläche).
* Werte kommen alle 5 s direkt von den Verbindungen (ohne Datenbank), Verlaufslinien jede Minute. Im Hintergrund-Tab wird nicht abgefragt.
* Zustand je Kachel: *veraltet* (älter als 3 Leseintervalle, mind. 60 s), *Fehler*, *Verbindung gestoppt*, *Variable nicht gefunden*.
* **Anordnen:** im Bearbeiten-Modus Kacheln mit der Maus verschieben oder mit ◀ ▶ (Handy). Das Raster passt die Spaltenzahl an die Breite an (Handy 2 Spalten).
* Die neuen Kacheltypen (außer Wert/Anzeige/Alarme/Status) lesen aus einer Datenbank mit Verlauf, auch der internen. Die Abfragen eines Dashboards laufen nacheinander; Alle Datenbankwerte eines Dashboards gelten 30 s für alle Betrachter gemeinsam (Fehler 10 s), Balken, Heatmap und Zeitleiste werden 1–30 min zwischengespeichert. Gemessen mit 30 solchen Kacheln und 85 Tagen Daten: InfluxDB (14 Mio. Werte) 3,8 s beim ersten Aufruf, danach 0,3 s; PostgreSQL (4,4 Mio.) 5,7 s, danach 0,9 s.
* Bilder: SVG mit Skripten, Links, externen Verweisen oder DOCTYPE wird abgelehnt und mit CSP `sandbox` ausgeliefert; Betrachter erreichen nur Bilder freigegebener Dashboards. Nicht mehr verwendete Bilder werden nach einem Tag gelöscht, Bilder sind in Sicherung und Export enthalten. Hochladen über die Oberfläche oder `POST /api/dashboards/images` (Schreib-Token), **nicht über MCP**.
* Zeiträume 12 h, 2, 3 und 30 Tage gibt es auch für Verlaufslinien.
* Mehrere Dashboards möglich* Mehrere Dashboards möglich (höchstens 50 mit je 60 Kacheln). Kacheln verweisen über Verbindungs- und Variablennamen; Export/Import der Konfiguration enthält die Dashboards.

## Rechte

Admin und Bearbeiter legen Dashboards an und ändern sie. Betrachter sehen Dashboards mit **Für Betrachter sichtbar** (Standard an).

## Als App installieren (PWA)

Der Collector bringt ein Web-App-Manifest (Start auf `/dashboard`) und einen Service Worker mit, der nur die Oberfläche zwischenspeichert – nie Messwerte oder `/api`.

* Installieren klappt nur über **HTTPS** (`HTTPS=1`, eigenes Zertifikat oder Reverse-Proxy) oder über `localhost`. Über `http://<IP>` bieten Browser nur eine Verknüpfung an.
* Android/Chrome: Menü → *App installieren*. iOS/Safari: Teilen → *Zum Home-Bildschirm*.
* Alternativ die [Android-App](android.md): läuft auch über `http://` im LAN, mit Widget und Alarm-Meldungen.
* Bei selbstsigniertem Zertifikat muss das Zertifikat auf dem Gerät als vertrauenswürdig installiert sein, sonst verweigern die Browser die Installation.
