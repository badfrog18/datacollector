# Smart home: Shelly, Tasmota, Home Assistant, IP-Symcon, Creality

## Shelly

* Just enter the IP; the generation is detected automatically (Gen1 via `/status`, Gen2/Gen3/Gen4 via `/rpc/Shelly.GetStatus`).
* With password protection: Gen1 user + password, Gen2+ only the password (user is always `admin`).
* Values e.g. `switch:0.apower`, `switch:0.aenergy.total`, `em:0.total_act_power` (Gen2+) or `meters[0].power`, `relays[0].ison` (Gen1).

<!-- AUTO:conn:shelly -->
**Shelly** – Shelly devices directly in the network (Gen1 via /status, Gen2/Gen3/Gen4 via RPC). Search variables lists all measured values, e.g. switch:0.apower or emeters[0].power.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| IP address (required) |  |  |
| Generation | `automatic` | With a password it is best to choose a fixed one: otherwise the device’s response decides how it is sent (Gen1 readable, Gen2+ only as a hash). · Options: `automatic`, `Gen1`, `Gen2+` |
| Users |  | Gen2+: always 'admin'. Empty = no password protection |
| Password |  | 🔒 never shown or exported |
| Timeout (s) | `5` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Value (required) |  | e.g. switch:0.apower, em:0.total_act_power, meters[0].power |
| Data type | `auto` | Options: `auto`, `number`, `bool`, `text` |
<!-- /AUTO -->

## Tasmota

* IP address; user/password only if a web password is set (default user `admin`).
* `Status 0` is read; values e.g. `StatusSNS.ENERGY.Power`, `StatusSNS.ENERGY.Total`, `StatusSTS.POWER` (ON/OFF becomes 1/0).

<!-- AUTO:conn:tasmota -->
**Tasmota** – Tasmota devices via HTTP (Status 0). E.g. StatusSNS.ENERGY.Power or StatusSNS.DS18B20.Temperature.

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
| Value (required) |  | e.g. StatusSNS.ENERGY.Power, StatusSTS.POWER |
| Data type | `auto` | Options: `auto`, `number`, `bool`, `text` |
<!-- /AUTO -->

## Home Assistant

* URL, e.g. `http://192.168.178.60:8123`, and a **long-lived access token** (Profile → Security → Long-lived access tokens).
* Variable = entity (`sensor.pv_power`), optionally an attribute (`current_temperature`). `unavailable`/`unknown` are skipped, `on`/`off` becomes 1/0.
* All entities are read with one request per cycle.

<!-- AUTO:conn:homeassistant -->
**Home Assistant** – Reads states and attributes of any entities via the REST API (create a long-lived access token in the HA profile under 'Security').

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| Home Assistant URL (required) |  | e.g. http://192.168.178.60:8123 |
| Long-lived access token (required) |  | 🔒 never shown or exported |
| Verify TLS certificate | `yes` | Options: `yes`, `no` |
| Timeout (s) | `10` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Entity (required) |  | e.g. sensor.pv_leistung |
| Attribute (optional) |  | Empty = state. Otherwise e.g. temperature, current_position |
| Data type | `auto` | Options: `auto`, `number`, `bool`, `text` |
<!-- /AUTO -->

## IP-Symcon

* URL with port, e.g. `http://192.168.178.40:3777`. User = **licence email**, password = **remote access password** (core instances → remote access).
* Variable = object ID (e.g. `12345`). All variables are read together in one request.
* **Search variables** lists all variables with their location in the object tree (max. 2000); "Search from object ID" limits it to one category.

<!-- AUTO:conn:ipsymcon -->
**IP-Symcon** – Reads variables via the JSON-RPC API of IP-Symcon (port 3777). Login: licence e-mail + remote access password (core instances → remote access).

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| IP-Symcon URL (required) |  | e.g. http://192.168.178.40:3777 |
| User (licence e-mail) (required) |  |  |
| Remote access password (required) |  | 🔒 never shown or exported |
| Search from object ID | `0` | 0 = whole object tree |
| Timeout (s) | `5` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Variable ID (required) |  | Object ID of the variable, e.g. 12345 |
| Data type | `auto` | Options: `auto`, `number`, `bool`, `text` |
<!-- /AUTO -->

## Creality 3D printers

* For printers running Creality OS: **K2 Pro**, K2 Plus, K2, K1, K1C, K1 Max, Hi, Ender-3 V3. Just enter the **IP address** (port 9999, no login, no root).
* Reads nozzle, bed and chamber temperature (actual/target), print status (code and text `idle`/`printing`/`paused`/`completed`/`stopped`/`error`), progress, remaining time, print time, file name, layer, fans and error code. **Search variables** lists everything the printer delivers.
* The connection stays open; if the printer is silent for a while the collector requests the full state and reconnects after "Data stale after (s)" (default 30). Only queries are sent, the printer is not controlled.
* The interface is not officially documented. Confirmed on a real K2 Pro (display firmware 1.1.8.3); other models only tested against a replica (see `GERAETE.md`).

<!-- AUTO:conn:creality -->
**Creality 3D printer (K1/K2)** – Creality printers with Creality OS (K2 Pro, K2 Plus, K2, K1, K1C, K1 Max, Hi, Ender-3 V3) via the local WebSocket interface (port 9999, no root). Temperatures with setpoints, print status, progress, remaining time, file, fans, errors. Read only.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| IP address (required) |  | IP of the printer (Settings → Network on the display) |
| Port | `9999` |  |
| Timeout (s) | `5` | Connection setup and waiting for the first data |
| Data stale after (s) | `30` | If nothing arrives from the printer for this long, the connection is considered faulty and is re-established. At least 15. |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Value (required) | `nozzleTemp` | Key from the data stream, e.g. nozzleTemp, targetNozzleTemp, bedTemp0, boxTemp, printProgress, printLeftTime, status, fileName, modelFanPct, err.errcode. “Browse” lists all values the printer delivers. |
| Data type | `auto` | Options: `auto`, `number`, `bool`, `text` |
<!-- /AUTO -->

## Troubleshooting

| Message / behaviour | Cause and fix |
|---|---|
| 401 Unauthorized | Wrong password/token. Home Assistant: token expired or deleted. |
| IP-Symcon: login error | Use licence email + remote access password, not the console password. |
| Value missing at times | Device reports `unavailable` – deliberately not written. |
