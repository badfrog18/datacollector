# EtherNet/IP (CIP)

EtherNet/IP over TCP 44818 using the pycomm3 library. The **controller** setting selects the access method:

| Controller | Variables | Test status |
|---|---|---|
| **Allen-Bradley Logix / Micro800** (ControlLogix, CompactLogix, GuardLogix, Micro800) | symbolic tags incl. structures (`Motor.Status`), arrays (`Values[3]`) and program tags (`Program:Main.Counter`); **Search variables** reads the tag list | 📄 |
| **Omron NJ/NX** | global variables published as **network variables** in Sysmac Studio (Read Tag, data type taken from the reply) | 🧪 |
| **Generic** | CIP object attributes of any EtherNet/IP device (drives, gateways, I/O nodes) as `@class/instance/attribute`, e.g. `@1/1/7` (product name) | 🧪 |

Test status: see the [device list](https://github.com/badfrog18/datacollector/blob/main/GERAETE.md).

## Notes

* **Route/slot:** for ControlLogix racks enter the CPU slot (e.g. `1`, empty = 0) or a CIP route. CompactLogix, Micro800 and Omron: leave empty.
* **Data type** `auto` takes the type from the reply; for *Generic* set the type if the attribute returns raw bytes.
* Structures are split into individual fields as with S7.
* A broken connection leads to a reconnect; a wrong tag only to an error on that variable.
* Nothing is ever written to the controller.

<!-- AUTO:conn:enip -->
**EtherNet/IP (CIP)** – EtherNet/IP for Allen-Bradley ControlLogix/CompactLogix/Micro800 (symbolic tags, browse tag list), Omron NJ/NX (published network variables) and CIP object attributes of any EtherNet/IP device.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| IP address (required) |  |  |
| Controller | `Allen-Bradley Logix / Micro800` | Logix: the tag list is loaded when connecting. Omron: only variables marked as network variable in Sysmac Studio (Network Publish: Input/Output). Generic: @class/instance/attribute. · Options: `Allen-Bradley Logix / Micro800`, `Omron NJ/NX`, `Generic (CIP objects)` |
| Slot or CIP route (optional) |  | ControlLogix: slot of the CPU, e.g. 1 (empty = 0). Complex route e.g. backplane/2/enet/10.0.0.5/backplane/0. CompactLogix, Micro800, Omron: leave empty. |
| Port | `44818` |  |
| Load program tags (Logix) | `True` | Off: controller tags only, faster connection with very many program tags |
| Timeout (s) | `5` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Tag / address (required) |  | Logix: Motor.Speed, Program:Main.Counter, Values[3], Status.5 (bit). Omron: variable name. All: @class/instance/attribute, e.g. @1/1/7 (product name) |
| Data type | `auto` | auto: Logix and Omron report the type themselves. Specify it for @class/instance/attribute (auto = number up to 8 bytes). · Options: `auto`, `BOOL`, `SINT`, `INT`, `DINT`, `LINT`, `USINT`, `UINT`, `UDINT`, `ULINT`, `REAL`, `LREAL`, `STRING`, `SHORT_STRING` |
<!-- /AUTO -->

## Troubleshooting

| Message | Cause |
|---|---|
| Connection refused / timeout | port 44818 not reachable, wrong IP, firewall |
| Tag not found | wrong name, program tag without `Program:<name>.` or (Omron) variable not published as a network variable |
| Path destination unknown | wrong slot or route |
