# Zähler-Leseköpfe und AI-on-the-Edge

Zählerstände dieser Quellen werden beim **Variablen suchen** gleich als [Zähler](../meters.md) vorbelegt (Verbrauch je Tag/Monat/Jahr als Balken, Zählertausch und Überlauf werden ausgeglichen).

## Stromzähler (SML/D0-Lesekopf)

* Protokoll **SML** (die meisten modernen Zähler: eHZ, ISKRA MT175/MT631, EasyMeter, Logarex, Holley) – 9600 Baud 8N1. Am Zähler ggf. PIN eingeben und „InF on“ setzen, sonst fehlen Leistung und Nachkommastellen.
* Protokoll **D0 / IEC 62056-21** (ältere Zähler mit Textausgabe) – oft 300 Baud 7E1 mit Abfrage `/?!`.
* Anschluss seriell (nur Gerätename wie `/dev/ttyUSB0` oder `COM4`, keine `socket://`-Adressen) oder **TCP** (ser2net, WLAN-Leseköpfe im Transparent-/Bridge-Modus).
* Variable = **OBIS-Kennzahl**: `1-0:1.8.0` Bezug, `1-0:2.8.0` Einspeisung, `1-0:16.7.0` aktuelle Leistung. SML liefert Zählerstände meist in **Wh** – Faktor `0.001` für kWh und im Zähler-Abschnitt der Variable die Einheit auf kWh ändern.

<!-- AUTO:conn:sml_d0 -->
**Stromzähler (SML/D0-Lesekopf)** – Liest moderne Messeinrichtungen und Stromzähler über einen optischen IR-Lesekopf (SML oder D0). Variablen suchen zeigt alle OBIS-Werte des Zählers.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| Protokoll | `SML (binär)` | Die meisten modernen Zähler (eHZ, ISKRA, EasyMeter, Logarex) senden SML · Auswahl: `SML (binär)`, `D0 / IEC 62056-21 (Text)` |
| Anschluss | `Seriell (USB-Lesekopf)` | Auswahl: `Seriell (USB-Lesekopf)`, `TCP (ser2net, WLAN-Lesekopf)` |
| Schnittstelle |  | Linux/Docker: /dev/ttyUSB0, Windows: COM4 |
| IP (nur TCP) |  |  |
| Port (nur TCP) | `8888` |  |
| Baudrate | `9600` | SML: fast immer 9600. D0: oft 300 (Abfrage) oder 9600 · Auswahl: `300`, `1200`, `2400`, `4800`, `9600`, `19200` |
| Datenformat | `automatisch` | automatisch: SML 8N1, D0 7E1 · Auswahl: `automatisch`, `8N1`, `7E1` |
| D0: Abfrage senden (/?!) | `ja` | nein bei Zählern, die von selbst senden · Auswahl: `ja`, `nein` |
| Wartezeit auf Telegramm (s) | `10` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| OBIS-Kennzahl (Pflichtfeld) |  | z. B. 1-0:1.8.0 (Bezug), 1-0:2.8.0 (Einspeisung), 1-0:16.7.0 (Leistung) |
| Datentyp | `zahl` | Auswahl: `zahl`, `text` |
<!-- /AUTO -->

## WLAN-Lesekopf mit Tasmota

Für Hichi, bitShake, Volkszähler-WiFi u. a. mit Tasmota-SML-Skript. IP eintragen, **Variablen suchen** listet die Werte aus dem Skript (z. B. `MT681.Total_in`, `MT681.Power_cur`). `Total_in`/`Total_out` werden als Bezug/Einspeisung vorbelegt.

<!-- AUTO:conn:tasmota_meter -->
**Stromzähler (WLAN-Lesekopf, Tasmota)** – WLAN-Leseköpfe mit Tasmota-SML-Skript (z. B. Hichi, bitShake, Volkszähler-WiFi). Variablen suchen listet die Zählerwerte aus dem Skript, z. B. Total_in, Power_cur.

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
| Wert (Pflichtfeld) |  | z. B. MT681.Total_in oder SML.Power_curr (Name laut Tasmota-Skript) |
| Datentyp | `zahl` | Auswahl: `auto`, `zahl`, `bool`, `text` |
<!-- /AUTO -->

## Wasser-/Gaszähler (AI-on-the-Edge)

* Für [AI-on-the-Edge-Device](https://github.com/jomjol/AI-on-the-edge-device) auf einer ESP32-CAM. IP eintragen, **Variablen suchen** bietet Zählerstand, Verbrauch pro Minute, Rohwert und vorherigen Wert.
* Werte mit Lesefehler („Rate too high“, nicht erkannte Ziffern) werden nicht geschrieben.
* Der Zählerstand wird als **Wasser, m³** vorbelegt; für Gas im Variablen-Dialog die Zählerart ändern.
* Abfrageintervall auf die Erkennungsrunde abstimmen (meist 300 s).

<!-- AUTO:conn:aiontheedge -->
**Wasser-/Gaszähler (AI-on-the-Edge, ESP32-CAM)** – Liest den von AI-on-the-Edge-Device erkannten Zählerstand (ESP32-CAM am Wasser-, Gas- oder Stromzähler) über /json. Werte mit Lesefehler werden nicht geschrieben.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| IP-Adresse (Pflichtfeld) |  |  |
| Benutzer |  | Nur wenn in der Gerätekonfiguration ein Passwort gesetzt ist |
| Passwort |  | 🔒 wird nie angezeigt oder exportiert |
| Werte mit Lesefehler überspringen | `ja` | Auswahl: `ja`, `nein` |
| Timeout (s) | `10` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Zähler (Name in AI-on-the-Edge) | `main` | Standard: main |
| Wert | `value` | Auswahl: `value`, `rate`, `raw`, `pre` |
<!-- /AUTO -->

## Fehlerbehebung

| Meldung / Verhalten | Ursache und Lösung |
|---|---|
| Kein Telegramm | Lesekopf falsch herum/verrutscht, Baudrate/Protokoll falsch, Schnittstelle nicht durchgereicht. |
| Nur Zählerstand ohne Nachkommastellen/Leistung | Am Zähler PIN eingeben und „InF on“. |
| Tasmota: Keine Sensordaten | SML-Skript in Tasmota nicht aktiv. |
| AI-on-the-Edge: Werte fehlen | Erkennung fehlgeschlagen – im Gerät prüfen (Ausrichtung, Licht). |
