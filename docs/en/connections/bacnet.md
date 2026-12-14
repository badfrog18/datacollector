# BACnet/IP

BACnet/IP for building automation: heating, ventilation and air-conditioning controllers, meters, gateways. Reads `present-value` or another property of an object. Library: BACpypes3. Test status 🧪 (against a BACpypes3 test device), see the [device list](https://github.com/badfrog18/datacollector/blob/main/GERAETE.md).

## Specifying objects

| Notation | Meaning |
|---|---|
| `analog-input,1` | object type and instance |
| `AI1`, `AV:3`, `MSV7`, `BI2` | short form (AI/AO/AV, BI/BO/BV, MSI/MSO/MSV …) |
| property `present-value` | default; others e.g. `status-flags`, `units`, `priority-array` with **index** |

**Search variables** reads the device's object list (also for devices without segmentation) with name, description and unit; the unit is pre-filled when adding.

## Notes

* Several values are read in one **ReadPropertyMultiple** request (number per request configurable). If the device rejects it, the collector automatically falls back to single reads.
* Leave the **device instance** empty: it is discovered with Who-Is sent directly to the IP (unicast, also works in a Docker bridge network).
* Devices behind a **BACnet router** (e.g. MS/TP) via *Network:MAC behind router*, e.g. `2001:5` (MS/TP device 5 in network 2001).
* **Local UDP port** is automatic by default (0) so several BACnet connections can run at the same time. Only set 47808 if the device always sends replies to that port; then publish `47808/udp` on the Docker container or use host networking.
* If the device does not answer (timeout per request), the collector reconnects with an increasing pause.
* Nothing is ever written to the device.

<!-- AUTO:conn:bacnet -->
**BACnet/IP** – BACnet/IP for building automation (heating, ventilation, air conditioning, meters). Reads Present_Value or other properties of objects such as analog-input,1; search variables reads the device's object list. Devices behind a BACnet router (MS/TP) via network:MAC.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| IP address (required) |  | IP of the BACnet device or BACnet router. Also works in the Docker bridge network (unicast). |
| Port | `47808` | Default 47808 (0xBAC0) |
| Network:MAC behind router (optional) |  | Only for devices behind a BACnet router, e.g. MS/TP device 5 on network 2001: 2001:5 |
| Device instance (optional) |  | Device ID of the device. Empty = determine via Who-Is to the IP address. |
| Values per request | `20` | Read several values in one request (ReadPropertyMultiple). 1 = one by one. If the device does not support it, values are read one by one automatically. |
| Timeout (s) | `3` |  |
| Own UDP port | `0` | 0 = automatic (recommended, allows several connections). 47808 only if the device always sends replies to port 47808; then only one BACnet connection per collector. |
| Own IP (optional) |  | Only with several network cards, e.g. 192.168.178.60/24. Empty = automatic. |
| Own device instance | `4194302` | Device ID of the collector in the BACnet network. Must be unique in the network. |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Object (required) |  | Object type and instance, e.g. analog-input,1 or short AI1, AV:3, BI 2, MSV7 |
| Property | `present-value` | Default present-value. Others e.g. status-flags, out-of-service, priority-array, units |
| Array index (optional) |  | Only for array properties, e.g. 8 for priority-array priority 8 |
<!-- /AUTO -->

## Troubleshooting

| Message | Cause |
|---|---|
| Timeout | device does not answer on UDP 47808: check IP, firewall, VLAN; BBMD/router settings for other subnets |
| `unknown-object` | the object does not exist: use Search variables |
| `unknown-property` | this object does not have that property |
| Segmentation not supported | handled automatically; reduce *values per request* if needed |
