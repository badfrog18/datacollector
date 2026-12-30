# Connection types

Each type has its own settings. The tables on these pages are generated directly from the program, so they always match the user interface.

| Page | Types | Typical devices |
|---|---|---|
| [Siemens S7](s7.md) | S7CommPlus, PUT/GET | S7-1200 (incl. G2), S7-1500, S7-300/400 |
| [Modbus](modbus.md) | Modbus TCP, Modbus RTU, device templates | inverters, meters, wallboxes, heat pumps |
| [MQTT](mqtt.md) | MQTT | Zigbee2MQTT, ioBroker, openWB, ESPHome, Tasmota |
| [OPC UA](opcua.md) | OPC UA | PLCs, SCADA systems, KEPServer |
| [BACnet/IP](bacnet.md) | BACnet/IP | building automation: heating, ventilation, air conditioning, meters |
| [EtherNet/IP](ethernetip.md) | EtherNet/IP (CIP) | Allen-Bradley Logix/Micro800, Omron NJ/NX, CIP devices |
| [KNX](knx.md) | KNXnet/IP, ETS import | KNX IP interfaces and routers |
| [SNMP](snmp.md) | SNMP v1/v2c/v3 | routers, switches, NAS, UPS |
| [Energy](energy.md) | Fronius Solar API, KEBA (UDP), go-e, evcc | inverters, wallboxes |
| [Meter reading heads](meter-readers.md) | SML/D0 reading head, Tasmota reading head, AI-on-the-Edge | electricity, water, gas meters |
| [Smart home](smarthome.md) | Shelly, Tasmota, Home Assistant, IP-Symcon, Creality 3D printers | plugs, relays, sensors, 3D printers |
| [HTTP/REST (JSON)](http-json.md) | HTTP/REST | anything with a JSON interface |
| [Calculated (formula)](formula.md) | Formula | self-consumption, sums, differences from other values |
| [SQL as a source](sql-source.md) | MSSQL, MariaDB, PostgreSQL | values from other databases |
| [Simulator](simulator.md) | Simulator | test values without a device |

## General

* **Search variables** is available for almost every type. Found values can be expanded and collapsed by group, filtered and added in bulk.
* If a value is missing in a cycle (e.g. MQTT without a new message, SMA at night), nothing is written for that variable.
* Structs, arrays and JSON objects are split into individual fields (`Motor.Status.On`, `values[0]`).
* The interface never shows passwords or tokens. If the address, port or encryption of a connection changes, the password must be entered again.
* **Timeout:** at most 60 s, 300 s for SQL as a source, 120 s for the SML/D0 reading head. Larger values only take effect up to the limit.
* At most 8 connection tests and searches run at once, 16 more wait; beyond that the answer is "try again shortly" (429).

## Own device templates

On every connection, **Save as template …** stores the variables (all or only the selected ones) with address, data type, byte order, factor, offset, unit, meter and write settings – without IP, user, passwords, tags or measurement.

* **Device templates** below the connection list: all your templates with export (JSON), rename, delete and import. Built-in Modbus templates can be exported as a starting point.
* **Modbus:** your templates appear in the *Device template* selection as "Eigene: …" (Modbus TCP and RTU share templates). Addresses are stored 0-based and adapted to the addressing of the connection.
* **All other types** (except SQL as a source): when creating, *Variables from own device template*; for existing connections **From template …**.
* **Import** checks every file: max. 1 MB, JSON only, `format: "datacollector-template"`, every parameter against the schema of the connection type. Password fields and unknown parameters are dropped and reported. Max. 2000 variables per template, 200 templates.
* Templates are stored in the settings and are therefore included in the [configuration backup](../backup.md).
