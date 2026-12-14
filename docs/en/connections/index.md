# Connection types

Each type has its own settings. The tables on these pages are generated directly from the program, so they always match the user interface.

| Page | Types | Typical devices |
|---|---|---|
| [Siemens S7](s7.md) | S7CommPlus, PUT/GET | S7-1200 (incl. G2), S7-1500, S7-300/400 |
| [Modbus](modbus.md) | Modbus TCP, Modbus RTU, device templates | inverters, meters, wallboxes, heat pumps |
| [MQTT](mqtt.md) | MQTT | Zigbee2MQTT, ioBroker, openWB, ESPHome, Tasmota |
| [OPC UA](opcua.md) | OPC UA | PLCs, SCADA systems, KEPServer |
| [KNX](knx.md) | KNXnet/IP, ETS import | KNX IP interfaces and routers |
| [SNMP](snmp.md) | SNMP v1/v2c/v3 | routers, switches, NAS, UPS |
| [Energy](energy.md) | Fronius Solar API, KEBA (UDP), go-e, evcc | inverters, wallboxes |
| [Meter reading heads](meter-readers.md) | SML/D0 reading head, Tasmota reading head, AI-on-the-Edge | electricity, water, gas meters |
| [Smart home](smarthome.md) | Shelly, Tasmota, Home Assistant, IP-Symcon | plugs, relays, sensors |
| [HTTP/REST (JSON)](http-json.md) | HTTP/REST | anything with a JSON interface |
| [Calculated (formula)](formula.md) | Formula | self-consumption, sums, differences from other values |
| [SQL as a source](sql-source.md) | MSSQL, MariaDB, PostgreSQL | values from other databases |
| [Simulator](simulator.md) | Simulator | test values without a device |

## General

* **Search variables** is available for almost every type. Found values can be expanded and collapsed by group, filtered and added in bulk.
* If a value is missing in a cycle (e.g. MQTT without a new message, SMA at night), nothing is written for that variable.
* Structs, arrays and JSON objects are split into individual fields (`Motor.Status.On`, `values[0]`).
* The interface never shows passwords or tokens. If the address, port or encryption of a connection changes, the password must be entered again.
