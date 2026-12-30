# MQTT

Echt getestet. Der Collector **abonniert** Topics und merkt sich die letzte Nachricht. Pro Abfrageintervall wird dieser Wert geschrieben; mit „MQTT-Werte schreiben: nur neue Nachrichten“ nur, wenn seit dem letzten Zyklus etwas Neues kam.

* **Topic:** Wildcards `+`/`#` sind erlaubt, dann zählt die neueste passende Nachricht.
* **JSON-Pfad** (optional): `ENERGY.Power`, `sensors[0].value`. Schlüssel mit Punkten wie die OBIS-Kennzahl `1.8.0` gehen direkt (`1.8.0`, verschachtelt `SML.1.8.0`).
* **Datentyp** auto/zahl/bool/text. `ON/OFF`, `true/false`, `ein/aus` werden zu bool.
* **Variablen suchen** lauscht 5 s auf dem Topic-Filter (Standard `#`) und listet alle Topics bzw. JSON-Felder mit aktuellem Wert.
* **Max. Alter:** verhindert, dass alte (z. B. retained) Werte endlos weitergeschrieben werden, wenn ein Gerät offline ist.
* **TLS:** das Broker-Zertifikat wird geprüft. Eigene CA als PEM in den Datenordner legen und unter *CA-Zertifikat* eintragen (z. B. `/data/mqtt-ca.pem`).
* **Grenzen je Verbindung:** 64 MB und 50 000 Topics im Speicher, danach fallen die ältesten Nachrichten weg (direkt abonnierte Topics bleiben). Nachrichten über 4 MB werden nicht ausgewertet, die Variable zeigt dann einen Fehler.

## Beispiele

| Quelle | Topic | JSON-Pfad |
|---|---|---|
| Tasmota-Steckdose | `tele/steckdose1/SENSOR` | `ENERGY.Power` |
| Zigbee2MQTT-Thermometer | `zigbee2mqtt/wohnzimmer` | `temperature` |
| openWB 2.x Ladeleistung | `openWB/chargepoint/1/get/power` | – |
| openWB 1.9 Zählerstand | `openWB/lp/1/kWhCounter` | – |
| AMIS-Leser (Netz OÖ), Bezug in Wh | `amis/data` | `1.8.0` |
| AMIS-Leser, Saldo in W | `amis/data` | `saldo` |

## Einstellungen

<!-- AUTO:conn:mqtt -->
**MQTT** – Abonniert Topics eines MQTT-Brokers (z. B. Mosquitto, Tasmota, Shelly, Zigbee2MQTT). Werte als Zahl/Text oder aus JSON per Pfad.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| Broker-Adresse (Pflichtfeld) |  |  |
| Port | `1883` |  |
| Benutzer |  |  |
| Passwort |  | 🔒 wird nie angezeigt oder exportiert |
| TLS | `aus` | Meist Port 8883 · Auswahl: `aus`, `an` |
| CA-Zertifikat (Datei) |  | Nur bei eigener CA/selbstsigniertem Broker: PEM-Datei im Datenordner |
| Client-ID |  | Leer = automatisch |
| QoS | `0` | Auswahl: `0`, `1` |
| MQTT-Werte schreiben | `jeder Zyklus` | 'jeder Zyklus': letzter Wert in jedem Abfrageintervall. 'nur neue Nachrichten': nur wenn seit dem letzten Zyklus etwas kam. · Auswahl: `jeder Zyklus`, `nur neue Nachrichten` |
| Suchen: Topic-Filter | `#` | z. B. tele/# oder shellies/# |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Topic (Pflichtfeld) |  | z. B. tele/pv/SENSOR. Wildcards + und # erlaubt (letzte Nachricht zählt). |
| JSON-Pfad |  | z. B. ENERGY.Power oder data[0].temp. Leer = ganze Nachricht. |
| Datentyp | `auto` | Auswahl: `auto`, `zahl`, `bool`, `text` |
| Max. Alter (s) |  | Ältere Werte nicht schreiben. Leer = egal. |
<!-- /AUTO -->

## Fehlerbehebung

| Meldung / Verhalten | Ursache und Lösung |
|---|---|
| noch kein Wert empfangen | Topic falsch oder Gerät sendet selten. Mit *Variablen suchen* prüfen. |
| Wert bleibt stehen | retained Nachricht eines Offline-Geräts → *Max. Alter* setzen. |
| TLS-Fehler | CA-Datei fehlt oder Hostname passt nicht zum Zertifikat. |
