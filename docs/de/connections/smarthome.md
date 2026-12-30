# Smart Home: Shelly, Tasmota, Home Assistant, IP-Symcon, Creality

## Shelly

* Nur IP eintragen, die Generation wird automatisch erkannt (Gen1 über `/status`, Gen2/Gen3/Gen4 über `/rpc/Shelly.GetStatus`).
* Mit Passwortschutz: Gen1 Benutzer + Passwort, Gen2+ nur das Passwort (Benutzer ist immer `admin`).
* Werte z. B. `switch:0.apower`, `switch:0.aenergy.total`, `em:0.total_act_power` (Gen2+) oder `meters[0].power`, `relays[0].ison` (Gen1).

<!-- AUTO:conn:shelly -->
**Shelly** – Shelly-Geräte direkt im Netzwerk (Gen1 über /status, Gen2/Gen3/Gen4 über RPC). Variablen suchen listet alle Messwerte, z. B. switch:0.apower oder emeters[0].power.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| IP-Adresse (Pflichtfeld) |  |  |
| Generation | `automatisch` | Mit Passwort am besten fest wählen: Sonst bestimmt die Antwort des Geräts, wie es gesendet wird (Gen1 lesbar, Gen2+ nur als Prüfsumme). · Auswahl: `automatisch`, `Gen1`, `Gen2+` |
| Benutzer |  | Gen2+: immer 'admin'. Leer = kein Passwortschutz |
| Passwort |  | 🔒 wird nie angezeigt oder exportiert |
| Timeout (s) | `5` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Wert (Pflichtfeld) |  | z. B. switch:0.apower, em:0.total_act_power, meters[0].power |
| Datentyp | `auto` | Auswahl: `auto`, `zahl`, `bool`, `text` |
<!-- /AUTO -->

## Tasmota

* IP-Adresse; Benutzer/Passwort nur, wenn ein Web-Passwort gesetzt ist (Benutzer Standard `admin`).
* Gelesen wird `Status 0`; Werte z. B. `StatusSNS.ENERGY.Power`, `StatusSNS.ENERGY.Total`, `StatusSTS.POWER` (ON/OFF wird zu 1/0).

<!-- AUTO:conn:tasmota -->
**Tasmota** – Tasmota-Geräte über HTTP (Status 0). Z. B. StatusSNS.ENERGY.Power oder StatusSNS.DS18B20.Temperature.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| IP-Adresse (Pflichtfeld) |  |  |
| Benutzer |  | Nur wenn ein Web-Passwort gesetzt ist (Standard: admin) |
| Passwort |  | 🔒 wird nie angezeigt oder exportiert |
| Timeout (s) | `5` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Wert (Pflichtfeld) |  | z. B. StatusSNS.ENERGY.Power, StatusSTS.POWER |
| Datentyp | `auto` | Auswahl: `auto`, `zahl`, `bool`, `text` |
<!-- /AUTO -->

## Home Assistant

* URL, z. B. `http://192.168.178.60:8123`, und ein **Langzeit-Zugriffstoken** (Profil → Sicherheit → Langlebige Zugriffstoken).
* Variable = Entität (`sensor.pv_leistung`), optional ein Attribut (`current_temperature`). `unavailable`/`unknown` werden übersprungen, `on`/`off` wird zu 1/0.
* Alle Entitäten werden pro Zyklus mit einer Anfrage gelesen.

<!-- AUTO:conn:homeassistant -->
**Home Assistant** – Liest Zustände und Attribute beliebiger Entitäten über die REST-API (Langzeit-Zugriffstoken im HA-Profil unter 'Sicherheit' erstellen).

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| Home-Assistant-URL (Pflichtfeld) |  | z. B. http://192.168.178.60:8123 |
| Langzeit-Zugriffstoken (Pflichtfeld) |  | 🔒 wird nie angezeigt oder exportiert |
| TLS-Zertifikat prüfen | `ja` | Auswahl: `ja`, `nein` |
| Timeout (s) | `10` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Entität (Pflichtfeld) |  | z. B. sensor.pv_leistung |
| Attribut (optional) |  | Leer = Zustand (state). Sonst z. B. temperature, current_position |
| Datentyp | `auto` | Auswahl: `auto`, `zahl`, `bool`, `text` |
<!-- /AUTO -->

## IP-Symcon

* URL mit Port, z. B. `http://192.168.178.40:3777`. Benutzer = **Lizenz-E-Mail**, Passwort = **Fernzugriff-Passwort** (Kern-Instanzen → Fernzugriff).
* Variable = Objekt-ID (z. B. `12345`). Alle Variablen werden gesammelt in einer Anfrage gelesen.
* **Variablen suchen** listet alle Variablen mit Ort im Objektbaum (max. 2000); „Suchen ab Objekt-ID“ beschränkt auf eine Kategorie.

<!-- AUTO:conn:ipsymcon -->
**IP-Symcon** – Liest Variablen über die JSON-RPC-API von IP-Symcon (Port 3777). Anmeldung: Lizenz-E-Mail + Fernzugriff-Passwort (Kern-Instanzen → Fernzugriff).

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| IP-Symcon-URL (Pflichtfeld) |  | z. B. http://192.168.178.40:3777 |
| Benutzer (Lizenz-E-Mail) (Pflichtfeld) |  |  |
| Fernzugriff-Passwort (Pflichtfeld) |  | 🔒 wird nie angezeigt oder exportiert |
| Suchen ab Objekt-ID | `0` | 0 = ganzer Objektbaum |
| Timeout (s) | `5` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Variablen-ID (Pflichtfeld) |  | Objekt-ID der Variable, z. B. 12345 |
| Datentyp | `auto` | Auswahl: `auto`, `zahl`, `bool`, `text` |
<!-- /AUTO -->

## Creality-3D-Drucker

* Für Drucker mit Creality OS: **K2 Pro**, K2 Plus, K2, K1, K1C, K1 Max, Hi, Ender-3 V3. Nur die **IP-Adresse** eintragen (Port 9999, ohne Anmeldung, ohne Root).
* Gelesen werden Düsen-, Bett- und Kammertemperatur (Ist/Soll), Druckstatus (Code und Text `idle`/`printing`/`paused`/`completed`/`stopped`/`error`), Fortschritt, Restzeit, Druckdauer, Dateiname, Schicht, Lüfter und Fehlercode. **Variablen suchen** listet alles, was der Drucker liefert.
* Die Verbindung bleibt offen; sendet der Drucker länger nichts, fragt der Collector den vollen Zustand ab und verbindet nach „Daten veraltet nach (s)“ (Standard 30) neu. Es werden nur Abfragen gesendet, der Drucker wird nicht gesteuert.
* Die Schnittstelle ist nicht offiziell dokumentiert. Am echten K2 Pro (Display-Firmware 1.1.8.3) bestätigt, andere Modelle nur gegen eine Nachbildung geprüft (siehe `GERAETE.md`).

<!-- AUTO:conn:creality -->
**Creality 3D-Drucker (K1/K2)** – Creality-Drucker mit Creality OS (K2 Pro, K2 Plus, K2, K1, K1C, K1 Max, Hi, Ender-3 V3) über die lokale WebSocket-Schnittstelle (Port 9999, ohne Root). Temperaturen samt Soll, Druckstatus, Fortschritt, Restzeit, Datei, Lüfter, Fehler. Nur lesen.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| IP-Adresse (Pflichtfeld) |  | IP des Druckers (Einstellungen → Netzwerk am Display) |
| Port | `9999` |  |
| Timeout (s) | `5` | Verbindungsaufbau und Warten auf die ersten Daten |
| Daten veraltet nach (s) | `30` | Kommt so lange nichts vom Drucker, gilt die Verbindung als gestört und wird neu aufgebaut. Mindestens 15. |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Wert (Pflichtfeld) | `nozzleTemp` | Schlüssel aus dem Datenstrom, z. B. nozzleTemp, targetNozzleTemp, bedTemp0, boxTemp, printProgress, printLeftTime, status, fileName, modelFanPct, err.errcode. „Suchen“ listet alle Werte, die der Drucker liefert. |
| Datentyp | `auto` | Auswahl: `auto`, `zahl`, `bool`, `text` |
<!-- /AUTO -->

## Fehlerbehebung

| Meldung / Verhalten | Ursache und Lösung |
|---|---|
| 401 Unauthorized | Passwort/Token falsch. Home Assistant: Token abgelaufen oder gelöscht. |
| IP-Symcon: Fehler bei Anmeldung | Lizenz-E-Mail + Fernzugriff-Passwort verwenden, nicht das Konsolen-Passwort. |
| Wert fehlt zeitweise | Gerät liefert `unavailable` – wird absichtlich nicht geschrieben. |
