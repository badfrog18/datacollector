# Meter reading heads and AI-on-the-Edge

Meter readings from these sources are preset as [meters](../meters.md) by **Search variables** (consumption per day/month/year as bars; meter replacement and overflow are corrected).

## Electricity meter (SML/D0 reading head)

* Protocol **SML** (most modern meters: eHZ, ISKRA MT175/MT631, EasyMeter, Logarex, Holley) – 9600 baud 8N1. Enter the PIN on the meter and set "InF on" if needed, otherwise power and decimals are missing.
* Protocol **D0 / IEC 62056-21** (older meters with text output) – often 300 baud 7E1 with request `/?!`.
* Connection serial (device name only, such as `/dev/ttyUSB0` or `COM4`, no `socket://` addresses) or **TCP** (ser2net, Wi-Fi reading heads in transparent/bridge mode).
* Variable = **OBIS code**: `1-0:1.8.0` import, `1-0:2.8.0` export, `1-0:16.7.0` current power. SML usually delivers readings in **Wh** – use factor `0.001` for kWh and change the unit to kWh in the meter section of the variable.

<!-- AUTO:conn:sml_d0 -->
**Electricity meter (SML/D0 reading head)** – Reads smart meters and electricity meters via an optical IR reading head (SML or D0). Search variables shows all OBIS values of the meter.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| Log | `SML (binary)` | Most modern meters (eHZ, ISKRA, EasyMeter, Logarex) send SML · Options: `SML (binary)`, `D0 / IEC 62056-21 (text)` |
| Port / device | `Serial (USB reading head)` | Options: `Serial (USB reading head)`, `TCP (ser2net, Wi-Fi reading head)` |
| Interface |  | Linux/Docker: /dev/ttyUSB0, Windows: COM4 |
| IP (TCP only) |  |  |
| Port (TCP only) | `8888` |  |
| Baud rate | `9600` | SML: almost always 9600. D0: often 300 (request) or 9600 · Options: `300`, `1200`, `2400`, `4800`, `9600`, `19200` |
| Data format | `automatic` | automatic: SML 8N1, D0 7E1 · Options: `automatic`, `8N1`, `7E1` |
| D0: send request (/?!) | `yes` | no for meters that send by themselves · Options: `yes`, `no` |
| Waiting time for telegram (s) | `10` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| OBIS code (required) |  | e.g. 1-0:1.8.0 (import), 1-0:2.8.0 (export), 1-0:16.7.0 (power) |
| Data type | `number` | Options: `number`, `text` |
<!-- /AUTO -->

## Wi-Fi reading head with Tasmota

For Hichi, bitShake, Volkszähler WiFi and others with a Tasmota SML script. Enter the IP; **Search variables** lists the values from the script (e.g. `MT681.Total_in`, `MT681.Power_cur`). `Total_in`/`Total_out` are preset as import/export.

<!-- AUTO:conn:tasmota_meter -->
**Electricity meter (Wi-Fi reading head, Tasmota)** – Wi-Fi reading heads with Tasmota SML script (e.g. Hichi, bitShake, Volkszähler WiFi). Search variables lists the meter values from the script, e.g. Total_in, Power_cur.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| IP address (required) |  |  |
| Users |  | Only if a web password is set (default: admin) |
| Password |  | 🔒 never shown or exported |
| Timeout (s) | `5` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Value (required) |  | e.g. MT681.Total_in or SML.Power_curr (name according to Tasmota script) |
| Data type | `number` | Options: `auto`, `number`, `bool`, `text` |
<!-- /AUTO -->

## Water/gas meter (AI-on-the-Edge)

* For [AI-on-the-Edge-Device](https://github.com/jomjol/AI-on-the-edge-device) on an ESP32-CAM. Enter the IP; **Search variables** offers meter reading, consumption per minute, raw value and previous value.
* Values with read errors ("Rate too high", unrecognised digits) are not written.
* The meter reading is preset as **water, m³**; for gas change the meter type in the variable dialog.
* Match the polling interval to the recognition round (usually 300 s).

<!-- AUTO:conn:aiontheedge -->
**Water/gas meter (AI-on-the-Edge, ESP32-CAM)** – Reads the meter reading recognised by AI-on-the-Edge-Device (ESP32-CAM on water, gas or electricity meter) via /json. Values with reading errors are not written.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| IP address (required) |  |  |
| Users |  | Only if a password is set in the device configuration |
| Password |  | 🔒 never shown or exported |
| Skip values with read errors | `yes` | Options: `yes`, `no` |
| Timeout (s) | `10` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Meter (name in AI-on-the-Edge) | `main` | Default: main |
| Value | `value` | Options: `value`, `rate`, `raw`, `pre` |
<!-- /AUTO -->

## Troubleshooting

| Message / behaviour | Cause and fix |
|---|---|
| No telegram | Reading head upside down/shifted, wrong baud rate/protocol, port not passed through. |
| Only reading without decimals/power | Enter PIN on the meter and set "InF on". |
| Tasmota: no sensor data | SML script not active in Tasmota. |
| AI-on-the-Edge: values missing | Recognition failed – check on the device (alignment, light). |
