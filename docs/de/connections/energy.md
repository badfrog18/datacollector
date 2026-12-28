# Energie: Fronius, KEBA, go-e, evcc

## Fronius (Solar API)

Nur IP eintragen, am Wechselrichter muss nichts eingestellt werden. **Variablen suchen** listet Leistungsfluss (`powerflow.Site.P_PV`, `P_Grid` – negativ = Einspeisung, `P_Load`, `P_Akku`), Wechselrichter- (`inverter.PAC.Value` …), Smart-Meter- (`meter.0.…`) und Speicherwerte. Nachts fehlende Werte werden nicht geschrieben.

Alternativ (oder zusätzlich) **Modbus TCP** mit den Vorlagen *Fronius (SunSpec Float)* und *Fronius Smart Meter* (Unit-ID 200), siehe [Modbus](modbus.md).

<!-- AUTO:conn:fronius_api -->
**Fronius (Solar API)** – Fronius-Wechselrichter (Symo, Primo, Gen24, Tauro) über die lokale Solar API – ohne Modbus. Liefert Leistungsfluss (PV, Netz, Verbrauch, Akku), Wechselrichter-, Smart-Meter- und Speicherwerte.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| IP-Adresse (Pflichtfeld) |  | IP des Wechselrichters bzw. Datamanagers |
| Wechselrichter-Nr. (DeviceId) | `1` |  |
| Timeout (s) | `5` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Wert (Pflichtfeld) |  | z. B. powerflow.Site.P_PV, powerflow.Site.P_Grid, inverter.PAC.Value, meter.0.PowerReal_P_Sum |
| Datentyp | `auto` | Auswahl: `auto`, `zahl`, `bool`, `text` |
<!-- /AUTO -->

## KEBA-Wallbox (UDP)

* Für KeContact P20/P30 c- und x-Serie. Bei der c-Serie muss DIP-Schalter **DSW1.3 auf ON** stehen.
* Werte: Ladeleistung `P`, Energie der Ladung `E pres`, Zählerstand `E total` (kWh), Ströme, Spannungen, Ladezustand.
* Die KEBA antwortet immer an **UDP-Port 7090**. Unter Docker/Unraid Netzwerktyp *Host* verwenden oder `7090/udp` freigeben. Läuft auf demselben Rechner schon **evcc** mit der KEBA, ist der Port belegt – dann die Werte über die evcc-Verbindung lesen.
* **P30 x-Serie (ab Software 1.11) und P40:** alternativ **Modbus TCP** mit der Vorlage *KEBA P30 x-Serie / P40*. UDP und Modbus nicht gleichzeitig verwenden.

<!-- AUTO:conn:keba -->
**KEBA Wallbox (UDP)** – KEBA KeContact P20/P30 c- und x-Serie über die UDP-Schnittstelle. Bei der c-Serie muss im Gerät DIP-Schalter DSW1.3 auf ON stehen. P30 x-Serie und P40 alternativ über Modbus TCP (Vorlage). Nicht gleichzeitig mit Modbus TCP verwenden.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| IP-Adresse (Pflichtfeld) |  |  |
| Timeout (s) | `2` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Wert | `P` | P = Ladeleistung, E pres = Energie aktuelle Ladung, E total = Zählerstand, State = Ladezustand · Auswahl: `State`, `Plug`, `Error1`, `Error2`, `Enable sys`, `Max curr`, `Curr user`, `Curr HW`, `Setenergy`, `Input`, `Output`, `U1`, `U2`, `U3`, `I1`, `I2`, `I3`, `P`, `PF`, `E pres`, `E total` |
<!-- /AUTO -->

## go-e Charger

IP eintragen und in der go-e-App unter *Internet → Erweiterte Einstellungen* die **lokale HTTP-API v2** aktivieren (ältere Geräte: API v1, wird automatisch erkannt). Werte: Ladeleistung gesamt und je Phase, Ströme, Spannungen, Energie der Ladung, Zählerstand, Status.

<!-- AUTO:conn:goe -->
**go-e Charger** – go-eCharger (HOMEfix, HOME+, Gemini) über die lokale HTTP-API. In der go-e-App unter Internet → Erweiterte Einstellungen „Lokale HTTP API v2“ aktivieren. Ältere Geräte nutzen API v1.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| IP-Adresse (Pflichtfeld) |  |  |
| Timeout (s) | `5` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Wert | `leistung` | Auswahl: `leistung`, `energie_ladung`, `energie_gesamt`, `zustand`, `strom_vorgabe`, `spannung_l1`, `spannung_l2`, `spannung_l3`, `strom_l1`, `strom_l2`, `strom_l3`, `leistung_l1`, `leistung_l2`, `leistung_l3`, `temperatur`, `fehler` |
| Eigener API-Schlüssel (optional) |  | Statt Wert direkt einen API-v2-Schlüssel lesen, z. B. nrg[11] oder cdi.value |
<!-- /AUTO -->

## evcc

evcc-URL eintragen (z. B. `http://192.168.178.60:7070`). **Variablen suchen** listet PV-, Netz-, Haus- und Akkuleistung sowie alle Ladepunkte (`loadpoints[0].chargePower`, `loadpoints[0].chargedEnergy` …). Praktisch für alle Wallboxen und Fahrzeuge, die evcc kennt (auch ABL, Easee). Fehlt die Ladespannung (`loadpoints[n].chargeVoltages`) nach einem evcc-Neustart, bis ein Auto angesteckt ist, gilt das als „kein Wert“ und nicht als Fehler.

<!-- AUTO:conn:evcc -->
**evcc** – Liest den Zustand von evcc (PV, Netz, Hausverbrauch, Akku, Ladepunkte, Fahrzeuge) über /api/state. Bequemer Weg, alle Wallboxen und Fahrzeuge zu erfassen, die evcc schon kennt.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| evcc-URL (Pflichtfeld) |  | z. B. http://192.168.178.60:7070 |
| Timeout (s) | `5` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Wert (Pflichtfeld) |  | z. B. pvPower, grid.power, homePower, batterySoc, loadpoints[0].chargePower, loadpoints[0].chargedEnergy |
| Datentyp | `auto` | Auswahl: `auto`, `zahl`, `bool`, `text` |
<!-- /AUTO -->

## Weitere Wallboxen

* **openWB:** über [MQTT](mqtt.md) (Broker = IP der openWB, Port 1883).
* **Alfen, Phoenix/Wallbe, Webasto, Mennekes:** [Modbus-Vorlagen](modbus.md).
* **ABL eMH** (Modbus ASCII) und **Easee** (nur Cloud) nicht direkt – über evcc.

## Fehlerbehebung

| Meldung / Verhalten | Ursache und Lösung |
|---|---|
| KEBA: keine Antwort | UDP 7090 nicht erreichbar (Docker-Bridge) oder von evcc belegt; DSW1.3 bei c-Serie. |
| go-e: 404 | lokale API v2 in der App aktivieren. |
| Fronius: Werte nachts leer | normal, der Wechselrichter schläft. |
