# Dashboard und App (PWA)

Seite **`/dashboard`** (Reiter **Dashboard** in Einstellungen und Verlauf): frei anordenbare Kacheln mit aktuellen Werten, auch auf dem Handy.

## Kacheln

| Typ | Zeigt |
|---|---|
| **Wert** | großer Wert mit Einheit und Zeitstempel |
| **Anzeige** | Halbkreis-Gauge mit Min/Max |
| **Verlaufslinie** | Sparkline über 15 min bis 7 Tage aus der gewählten Datenbank |

* Je Kachel: Titel, Breite 1–4, Höhe 1–3, Nachkommastellen, Warngrenzen *unter*/*über* (Kachel wird farbig; bei Anzeige und Verlaufslinie zusätzlich als Marke bzw. Fläche).
* Werte kommen alle 5 s direkt von den Verbindungen (ohne Datenbank), Verlaufslinien jede Minute. Im Hintergrund-Tab wird nicht abgefragt.
* Zustand je Kachel: *veraltet* (älter als 3 Leseintervalle, mind. 60 s), *Fehler*, *Verbindung gestoppt*, *Variable nicht gefunden*.
* **Anordnen:** im Bearbeiten-Modus Kacheln mit der Maus verschieben oder mit ◀ ▶ (Handy). Das Raster passt die Spaltenzahl an die Breite an (Handy 2 Spalten).
* Mehrere Dashboards möglich (höchstens 50 mit je 60 Kacheln). Kacheln verweisen über Verbindungs- und Variablennamen; Export/Import der Konfiguration enthält die Dashboards.

## Rechte

Admin und Bearbeiter legen Dashboards an und ändern sie. Betrachter sehen Dashboards mit **Für Betrachter sichtbar** (Standard an).

## Als App installieren (PWA)

Der Collector bringt ein Web-App-Manifest (Start auf `/dashboard`) und einen Service Worker mit, der nur die Oberfläche zwischenspeichert – nie Messwerte oder `/api`.

* Installieren klappt nur über **HTTPS** (`HTTPS=1`, eigenes Zertifikat oder Reverse-Proxy) oder über `localhost`. Über `http://<IP>` bieten Browser nur eine Verknüpfung an.
* Android/Chrome: Menü → *App installieren*. iOS/Safari: Teilen → *Zum Home-Bildschirm*.
* Alternativ die [Android-App](android.md): läuft auch über `http://` im LAN, mit Widget und Alarm-Meldungen.
* Bei selbstsigniertem Zertifikat muss das Zertifikat auf dem Gerät als vertrauenswürdig installiert sein, sonst verweigern die Browser die Installation.
