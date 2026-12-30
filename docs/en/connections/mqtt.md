# MQTT

Tested on real hardware. The collector **subscribes** to topics and remembers the latest message. That value is written once per polling interval; with "Write MQTT values: only new messages" only when something new has arrived since the last cycle.

* **Topic:** wildcards `+`/`#` are allowed; the newest matching message counts.
* **JSON path** (optional): `ENERGY.Power`, `sensors[0].value`. Keys containing dots, like the OBIS code `1.8.0`, work as is (`1.8.0`, nested `SML.1.8.0`).
* **Data type** auto/number/bool/text. `ON/OFF`, `true/false`, `ein/aus` become bool.
* **Search variables** listens for 5 s on the topic filter (default `#`) and lists all topics or JSON fields with their current value.
* **Max. age:** prevents old (e.g. retained) values from being written forever when a device is offline.
* **TLS:** the broker certificate is verified. Put your own CA as PEM into the data folder and enter it as *CA certificate* (e.g. `/data/mqtt-ca.pem`).
* **Limits per connection:** 64 MB and 50,000 topics in memory, then the oldest messages are dropped (directly subscribed topics stay). Messages over 4 MB are not evaluated; the variable shows an error.

## Examples

| Source | Topic | JSON path |
|---|---|---|
| Tasmota plug | `tele/plug1/SENSOR` | `ENERGY.Power` |
| Zigbee2MQTT thermometer | `zigbee2mqtt/livingroom` | `temperature` |
| openWB 2.x charging power | `openWB/chargepoint/1/get/power` | – |
| openWB 1.9 meter reading | `openWB/lp/1/kWhCounter` | – |
| AMIS reader (Netz OÖ), import in Wh | `amis/data` | `1.8.0` |
| AMIS reader, balance in W | `amis/data` | `saldo` |

## Settings

<!-- AUTO:conn:mqtt -->
**MQTT** – Subscribes to topics of an MQTT broker (e.g. Mosquitto, Tasmota, Shelly, Zigbee2MQTT). Values as number/text or from JSON via path.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| Broker address (required) |  |  |
| Port | `1883` |  |
| Users |  |  |
| Password |  | 🔒 never shown or exported |
| TLS | `off` | Usually port 8883 · Options: `off`, `on` |
| CA certificate (file) |  | Only with own CA/self-signed broker: PEM file in the data folder |
| Client-ID |  | Empty = automatic |
| QoS | `0` | Options: `0`, `1` |
| Write MQTT values | `every cycle` | 'every cycle': last value in every polling interval. 'only new messages': only if something arrived since the last cycle. · Options: `every cycle`, `only new messages` |
| Search: topic filter | `#` | e.g. tele/# or shellies/# |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Topic (required) |  | e.g. tele/pv/SENSOR. Wildcards + and # allowed (last message counts). |
| JSON path |  | e.g. ENERGY.Power or data[0].temp. Empty = whole message. |
| Data type | `auto` | Options: `auto`, `number`, `bool`, `text` |
| Max. age (s) |  | Do not write older values. Empty = any. |
<!-- /AUTO -->

## Troubleshooting

| Message / behaviour | Cause and fix |
|---|---|
| no value received yet | Wrong topic or device sends rarely. Check with *Search variables*. |
| Value does not change | Retained message of an offline device → set *Max. age*. |
| TLS error | CA file missing or hostname does not match the certificate. |
