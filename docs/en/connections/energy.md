# Energy: Fronius, KEBA, go-e, evcc

## Fronius (Solar API)

Just enter the IP; nothing needs to be configured on the inverter. **Search variables** lists the power flow (`powerflow.Site.P_PV`, `P_Grid` – negative = feed-in, `P_Load`, `P_Akku`), inverter (`inverter.PAC.Value` …), smart meter (`meter.0.…`) and battery values. Values missing at night are not written.

Alternatively (or additionally) use **Modbus TCP** with the templates *Fronius (SunSpec Float)* and *Fronius Smart Meter* (unit ID 200), see [Modbus](modbus.md).

<!-- AUTO:conn:fronius_api -->
**Fronius (Solar API)** – Fronius inverters (Symo, Primo, Gen24, Tauro) via the local Solar API – without Modbus. Provides power flow (PV, grid, consumption, battery), inverter, smart meter and storage values.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| IP address (required) |  | IP of the inverter or datamanager |
| Inverter no. (DeviceId) | `1` |  |
| Timeout (s) | `5` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Value (required) |  | e.g. powerflow.Site.P_PV, powerflow.Site.P_Grid, inverter.PAC.Value, meter.0.PowerReal_P_Sum |
| Data type | `auto` | Options: `auto`, `number`, `bool`, `text` |
<!-- /AUTO -->

## KEBA wallbox (UDP)

* For KeContact P20/P30 c- and x-series. On the c-series DIP switch **DSW1.3 must be ON**.
* Values: charging power `P`, energy of the session `E pres`, meter reading `E total` (kWh), currents, voltages, state.
* The KEBA always answers to **UDP port 7090**. Under Docker/Unraid use network type *host* or publish `7090/udp`. If **evcc** already talks to the KEBA on the same machine, the port is taken – read the values through the evcc connection instead.
* **P30 x-series (software 1.11 or later) and P40:** alternatively **Modbus TCP** with the template *KEBA P30 x-Serie / P40*. Do not use UDP and Modbus at the same time.

<!-- AUTO:conn:keba -->
**KEBA wallbox (UDP)** – KEBA KeContact P20/P30 c and x series via the UDP interface. On the c series DIP switch DSW1.3 must be ON. P30 x series and P40 alternatively via Modbus TCP (template). Do not use at the same time as Modbus TCP.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| IP address (required) |  |  |
| Timeout (s) | `2` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Value | `P` | P = charging power, E pres = energy current session, E total = meter reading, State = charging state · Options: `State`, `Plug`, `Error1`, `Error2`, `Enable sys`, `Max curr`, `Curr user`, `Curr HW`, `Setenergy`, `Input`, `Output`, `U1`, `U2`, `U3`, `I1`, `I2`, `I3`, `P`, `PF`, `E pres`, `E total` |
<!-- /AUTO -->

## go-e Charger

Enter the IP and enable the **local HTTP API v2** in the go-e app under *Internet → Advanced settings* (older devices: API v1, detected automatically). Values: total and per-phase charging power, currents, voltages, session energy, meter reading, status.

<!-- AUTO:conn:goe -->
**go-e Charger** – go-eCharger (HOMEfix, HOME+, Gemini) via the local HTTP API. In the go-e app under Internet → Advanced settings enable “Local HTTP API v2”. Older devices use API v1.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| IP address (required) |  |  |
| Timeout (s) | `5` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Value | `leistung` | Options: `leistung`, `energie_ladung`, `energie_gesamt`, `state`, `strom_vorgabe`, `spannung_l1`, `spannung_l2`, `spannung_l3`, `strom_l1`, `strom_l2`, `strom_l3`, `leistung_l1`, `leistung_l2`, `leistung_l3`, `temperatur`, `error` |
| Own API key (optional) |  | Read an API v2 key directly instead of a value, e.g. nrg[11] or cdi.value |
<!-- /AUTO -->

## evcc

Enter the evcc URL (e.g. `http://192.168.178.60:7070`). **Search variables** lists PV, grid, home and battery power plus all loadpoints (`loadpoints[0].chargePower`, `loadpoints[0].chargedEnergy` …). Handy for every wallbox and vehicle evcc supports (including ABL, Easee). If the charge voltage (`loadpoints[n].chargeVoltages`) is missing after an evcc restart until a car is plugged in, that counts as "no value", not as an error.

<!-- AUTO:conn:evcc -->
**evcc** – Reads the state of evcc (PV, grid, house consumption, battery, charge points, vehicles) via /api/state. Convenient way to capture all wallboxes and vehicles evcc already knows.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| evcc-URL (required) |  | e.g. http://192.168.178.60:7070 |
| Timeout (s) | `5` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Value (required) |  | e.g. pvPower, grid.power, homePower, batterySoc, loadpoints[0].chargePower, loadpoints[0].chargedEnergy |
| Data type | `auto` | Options: `auto`, `number`, `bool`, `text` |
<!-- /AUTO -->

## Other wallboxes

* **openWB:** via [MQTT](mqtt.md) (broker = IP of the openWB, port 1883).
* **Alfen, Phoenix/Wallbe, Webasto, Mennekes:** [Modbus templates](modbus.md).
* **ABL eMH** (Modbus ASCII) and **Easee** (cloud only) not directly – use evcc.

## Troubleshooting

| Message / behaviour | Cause and fix |
|---|---|
| KEBA: no answer | UDP 7090 not reachable (Docker bridge) or used by evcc; DSW1.3 on the c-series. |
| go-e: 404 | Enable local API v2 in the app. |
| Fronius: values empty at night | Normal, the inverter is asleep. |
