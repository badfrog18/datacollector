# Modbus TCP and Modbus RTU

## Modbus TCP

* Connection: IP, port (502), unit ID, byte/word order for 32/64-bit values (mostly ABCD, e.g. SMA, Fronius; some devices CDAB).
* **Addressing:** "0-based" = address as in the protocol. If the manual counts from 1 ("register 1" = first register), choose "1-based". Old notation 30001/40001 (3 = input, 4 = holding register): drop the leading digit and choose the *register type*, so 40001 → holding register, address 1, 1-based.
  Exception: SunSpec devices (Fronius, SolarEdge) and SMA use real register numbers like 40071 or 30775 – enter them directly with "0-based" (the device templates do this automatically).
* Variable: register type (holding FC3, input FC4, coil FC1, discrete input FC2), address, data type (INT16 … FLOAT64, BOOL, STRING). BOOL from a register: specify bit 0–15. Order and unit ID can be overridden per variable.
* Neighbouring registers are read in one request (max. 120). If the device rejects a block because of unused registers (e.g. Siemens PAC), the collector reads the gap-free sub-blocks. If the device allows only one value per request (e.g. KEBA), values are read individually. It remembers this.
* **Scale factor registers (SunSpec):** value = raw value × 10^SF. An **invalid raw value** (e.g. `0x8000`) is not written.

## Modbus RTU (RS485)

* **Serial:** USB-RS485 adapter, e.g. `/dev/ttyUSB0` (Linux/Pi/Docker) or `COM3` (Windows); baud rate, parity, stop bits as per device.
* Only device names are allowed as the interface, no addresses such as `socket://` or `rfc2217://`. For network gateways choose *RTU over TCP* (RFC 2217 is not supported; set the gateway to plain TCP).
* **RTU over TCP:** for gateways (Waveshare, USR …) that pass RTU frames unchanged over TCP. Gateways that translate to Modbus TCP are created as *Modbus TCP*.
* Several devices on the same bus: one connection, set a **different unit ID** on the variables. Several connections on the same port share it.
* **Docker/Unraid:** pass the adapter through as a *device*, ideally `/dev/serial/by-id/…`. **Raspberry Pi:** the service user is automatically in the `dialout` group.

## Device templates

Choose a **device template** in the connection; **Search variables** then lists the matching registers with data type and factor.

| Template | Unit ID | Notes |
|---|---|---|
| SMA inverter | 3 | Enable Modbus on the device. At night SMA returns "invalid" – not written. |
| Fronius (SunSpec Float) | 1 | On the inverter "Data export via Modbus: TCP" and **SunSpec Model Type: float**. |
| Fronius Smart Meter | 200 | Meter attached to the Fronius, read via its IP. |
| SolarEdge / SunSpec Int+SF | 1 | SunSpec with integer + scale factor. |
| Eastron SDM630/SDM120/SDM72 | 1 | Electricity meter, usually RS485. |
| KEBA P30 x-series / P40 | 255 | Wallbox, see [Energy](energy.md). |
| Alfen Eve | 1 | Enable "Active Load Balancing → Modbus TCP". |
| Phoenix Contact / Wallbe | 255 | EV-CC/EM-CP-PP-ETH, Modbus via DIP switch/web interface. |
| Webasto Unite / Vestel EVC04 | 255 | Load Management → Modbus TCP. |
| Webasto Next | 255 | Enable Modbus in the app/web interface. |
| Mennekes AMTRON Compact 2.0s | 50 | Modbus TCP in the web interface. |
| Huawei SUN2000 | 1 | Via SDongle/Smart Dongle. Grid/battery values only with smart meter (DTSU666-H) or LUNA2000. |
| Kostal Plenticore / plus / G3 | 71 | **Port 1502.** Word order CDAB by default. |
| Victron GX (Cerbo GX, Venus OS) | 100 | Enable Modbus TCP on the GX device. |
| Sungrow SH hybrid (RT/RS) | 1 | 32-bit values with low word first. |
| SolaX X1/X3 Hybrid G3/G4 | 1 | Voltage L2/L3 only on X3. G5/G6 and X1-Mini differ. |
| GoodWe ET/EH/BT/BH | 247 | Only with LAN module or firmware with Modbus TCP; older Wi-Fi sticks speak UDP 8899 only. |
| Growatt (protocol V1.24) | 1 | Usually RS485 (9600 baud) via Modbus RTU. |
| Lambda EU-L | 1 | First module (heat pump 1, boiler 1, heating circuit 1). Set energy counters to CDAB if values look wrong. |
| iDM Navigator 2.0 | 1 | Enable Modbus TCP in the Navigator. |
| Stiebel Eltron WPM via ISG | 1 | ISG web/plus required. Total counters = kWh part + 1000 × MWh part. Not for ventilation units (LWZ). |
| Nibe S series | 1 | S1155/S1255/S1156/S1256/S320/S325/S330/S332, SMO S40 with built-in Modbus TCP. |
| Siemens SENTRON PAC2200, PAC3200, PAC3120/3220, PAC4200, PAC4220 | as set on device | 7KM meters, Modbus TCP or RS485 (depending on the model). |
| Siemens SENTRON PAC5100/PAC5200 | as set on device | Energy only as counting pulses: kWh = `impulse_bezug` × `energie_je_impuls` / 1000 ([formula variable](formula.md)). |
| Siemens SENTRON PAC3100, PAC1020 | as set on device (PAC3100 factory 126) | RS485, PAC3100 factory setting 19200 baud 8N2. |
| Siemens SENTRON 7KT PAC1600 (3 templates) | 1 | RS485, factory setting 9600 baud 8N1. |

The templates from Huawei on are based on the manufacturer documentation and not yet tested on real hardware (📄 in the [device list](https://github.com/badfrog18/datacollector/blob/main/GERAETE.md)). Feedback welcome as a GitHub issue.

## Settings

<!-- AUTO:conn:modbus_tcp -->
**Modbus TCP** – Inverters, meters, heat pumps etc. via Modbus TCP (port 502). Device templates for inverters, meters, wallboxes and heat pumps.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| IP address (required) |  |  |
| Port | `502` |  |
| Unit-ID / Slave-ID | `1` | SMA: 3, Fronius/SolarEdge: 1 |
| Device template | `none` | With a template, 'Search variables' lists the matching registers to add · Options: `none`, `SMA inverter (unit ID 3)`, `Fronius (SunSpec Float)`, `SolarEdge / SunSpec Int+SF`, `Fronius Smart Meter (via inverter, unit ID 200)`, `Eastron SDM630/SDM120/SDM72 meter`, `KEBA P30 x-Serie / P40 Wallbox (Unit-ID 255)`, `Alfen Eve Wallbox (Unit-ID 1)`, `Phoenix Contact / Wallbe Wallbox (Unit-ID 255)`, `Webasto Unite / Vestel EVC04 Wallbox (Unit-ID 255)`, `Webasto Next Wallbox (Unit-ID 255)`, `Mennekes AMTRON Compact 2.0s Wallbox (Unit-ID 50)`, `Huawei SUN2000 inverter (unit ID 1)`, `Kostal Plenticore inverter (unit ID 71, port 1502)`, `Victron GX system (unit ID 100)`, `Sungrow SH hybrid inverter (unit ID 1)`, `SolaX X1/X3 Hybrid G3/G4 (unit ID 1)`, `GoodWe ET/EH/BT/BH hybrid (unit ID 247)`, `Growatt inverter (protocol V1.24, unit ID 1)`, `Lambda heat pump EU-L (unit ID 1)`, `iDM heat pump Navigator 2.0 (unit ID 1)`, `Stiebel Eltron heat pump WPM via ISG (unit ID 1)`, `Nibe heat pump S series (unit ID 1)`, `Siemens SENTRON PAC2200 / PAC2200CLP`, `Siemens SENTRON PAC3200 / PAC3200T`, `Siemens SENTRON PAC3120 / PAC3220`, `Siemens SENTRON PAC4200`, `Siemens SENTRON PAC4220`, `Siemens SENTRON PAC5100 / PAC5200`, `Siemens SENTRON PAC3100 (RS485)`, `Siemens SENTRON PAC1020 (RS485)`, `Siemens SENTRON PAC1600 7KT1651/7KT1652 (RS485)`, `Siemens SENTRON PAC1600 7KT1661/7KT1662 (RS485)`, `Siemens SENTRON PAC1600 7KT1665/7KT1666 (RS485)` |
| Byte/word order | `ABCD (Big Endian)` | For 32/64-bit values. Mostly ABCD, some devices CDAB. · Options: `ABCD (Big Endian)`, `CDAB (Word Swap)`, `BADC (Byte Swap)`, `DCBA (Little Endian)` |
| Addressing | `0-based` | 1-based: address 1 in the manual = register 0 in the protocol · Options: `0-based`, `1-based` |
| Timeout (s) | `3` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Register type | `Holding Register (FC3)` | Options: `Holding Register (FC3)`, `Input Register (FC4)`, `Coil (FC1)`, `Discrete input (FC2)` |
| Address (required) |  | Register number according to manual |
| Data type | `UINT16` | Options: `INT16`, `UINT16`, `INT32`, `UINT32`, `FLOAT32`, `INT64`, `UINT64`, `FLOAT64`, `BOOL`, `STRING` |
| Bit (BOOL from register only) |  | 0–15, empty = bit 0 |
| Length (registers, STRING only) | `8` |  |
| Different byte order | `as connection` | Options: `as connection`, `ABCD (Big Endian)`, `CDAB (Word Swap)`, `BADC (Byte Swap)`, `DCBA (Little Endian)` |
| Different unit ID |  | Empty = as connection |
| Scale register (SunSpec) |  | Address of an INT16 scale factor: value = raw value × 10^SF. Empty = none |
| Invalid raw value |  | e.g. 0x8000 or 0xFFFFFFFF: this value is not written |
<!-- /AUTO -->

<!-- AUTO:conn:modbus_rtu -->
**Modbus RTU (RS485)** – Meters, heat pumps, inverters etc. on the RS485 bus – via a USB RS485 adapter or a Modbus RTU over TCP gateway. Several devices on the bus: set unit ID per variable.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| Port / device | `Serial (RS485 adapter)` | Options: `Serial (RS485 adapter)`, `RTU over TCP (gateway)` |
| Interface |  | Linux/Docker: /dev/ttyUSB0 (pass the device through to the container), Windows: COM3 |
| Gateway IP (RTU over TCP only) |  |  |
| Gateway-Port | `502` |  |
| Baud rate | `9600` | Options: `1200`, `2400`, `4800`, `9600`, `19200`, `38400`, `57600`, `115200` |
| Parity | `none (N)` | Options: `none (N)`, `even (E)`, `odd (O)` |
| Stop bits | `1` | Options: `1`, `2` |
| Unit-ID / Slave-ID | `1` |  |
| Device template | `none` | With a template, 'Search variables' lists the matching registers to add · Options: `none`, `SMA inverter (unit ID 3)`, `Fronius (SunSpec Float)`, `SolarEdge / SunSpec Int+SF`, `Fronius Smart Meter (via inverter, unit ID 200)`, `Eastron SDM630/SDM120/SDM72 meter`, `KEBA P30 x-Serie / P40 Wallbox (Unit-ID 255)`, `Alfen Eve Wallbox (Unit-ID 1)`, `Phoenix Contact / Wallbe Wallbox (Unit-ID 255)`, `Webasto Unite / Vestel EVC04 Wallbox (Unit-ID 255)`, `Webasto Next Wallbox (Unit-ID 255)`, `Mennekes AMTRON Compact 2.0s Wallbox (Unit-ID 50)`, `Huawei SUN2000 inverter (unit ID 1)`, `Kostal Plenticore inverter (unit ID 71, port 1502)`, `Victron GX system (unit ID 100)`, `Sungrow SH hybrid inverter (unit ID 1)`, `SolaX X1/X3 Hybrid G3/G4 (unit ID 1)`, `GoodWe ET/EH/BT/BH hybrid (unit ID 247)`, `Growatt inverter (protocol V1.24, unit ID 1)`, `Lambda heat pump EU-L (unit ID 1)`, `iDM heat pump Navigator 2.0 (unit ID 1)`, `Stiebel Eltron heat pump WPM via ISG (unit ID 1)`, `Nibe heat pump S series (unit ID 1)`, `Siemens SENTRON PAC2200 / PAC2200CLP`, `Siemens SENTRON PAC3200 / PAC3200T`, `Siemens SENTRON PAC3120 / PAC3220`, `Siemens SENTRON PAC4200`, `Siemens SENTRON PAC4220`, `Siemens SENTRON PAC5100 / PAC5200`, `Siemens SENTRON PAC3100 (RS485)`, `Siemens SENTRON PAC1020 (RS485)`, `Siemens SENTRON PAC1600 7KT1651/7KT1652 (RS485)`, `Siemens SENTRON PAC1600 7KT1661/7KT1662 (RS485)`, `Siemens SENTRON PAC1600 7KT1665/7KT1666 (RS485)` |
| Byte/word order | `ABCD (Big Endian)` | For 32/64-bit values. Mostly ABCD, some devices CDAB. · Options: `ABCD (Big Endian)`, `CDAB (Word Swap)`, `BADC (Byte Swap)`, `DCBA (Little Endian)` |
| Addressing | `0-based` | 1-based: address 1 in the manual = register 0 in the protocol · Options: `0-based`, `1-based` |
| Timeout (s) | `1` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Register type | `Holding Register (FC3)` | Options: `Holding Register (FC3)`, `Input Register (FC4)`, `Coil (FC1)`, `Discrete input (FC2)` |
| Address (required) |  | Register number according to manual |
| Data type | `UINT16` | Options: `INT16`, `UINT16`, `INT32`, `UINT32`, `FLOAT32`, `INT64`, `UINT64`, `FLOAT64`, `BOOL`, `STRING` |
| Bit (BOOL from register only) |  | 0–15, empty = bit 0 |
| Length (registers, STRING only) | `8` |  |
| Different byte order | `as connection` | Options: `as connection`, `ABCD (Big Endian)`, `CDAB (Word Swap)`, `BADC (Byte Swap)`, `DCBA (Little Endian)` |
| Different unit ID |  | Empty = as connection |
| Scale register (SunSpec) |  | Address of an INT16 scale factor: value = raw value × 10^SF. Empty = none |
| Invalid raw value |  | e.g. 0x8000 or 0xFFFFFFFF: this value is not written |
<!-- /AUTO -->

## Troubleshooting

| Message / behaviour | Cause and fix |
|---|---|
| Illegal data address | Address off by 1 → switch 0-/1-based addressing, check register type. |
| Values absurdly large/small | Byte/word order (ABCD ↔ CDAB) or data type wrong. |
| Timeout | Check IP/port/unit ID; is Modbus enabled on the device? Only one client allowed (e.g. evcc already reads)? |
| RTU: no answer | Baud rate/parity/stop bits, A/B swapped, termination resistor. |
