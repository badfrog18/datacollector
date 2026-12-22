# Getting started

## 1. Create the first admin

The web UI is never reachable without login. On first access (`http://<server>:8090`) the **initial setup** asks for a **setup code**. It is

* in the log (Unraid: Docker → Datencollector → *Logs*, line `ERSTEINRICHTUNG`; Pi: `journalctl -u datacollector`),
* in the file `EINRICHTUNGSCODE.txt` in the data folder.

Enter the code and choose user name and password for the first admin. The Windows window is logged in automatically; create the first admin there in the *Users* tab.

The UI language is selected at the top right (and on the login page), see [Languages](languages.md).

## 2. Add a database

**Databases → + New database**: choose the type, enter credentials, *Test connection*, *Save*. Several databases can be written at the same time. Details: [Databases](databases.md).

On a fresh install an **Internal database** (SQLite) already exists, so this step can be skipped.

## 3. Add a connection

**+ New connection** → choose a type (e.g. *Siemens S7 (S7CommPlus)*, *Modbus TCP*, *Fronius (Solar API)*), enter the address. To try it without a device there is the **Simulator**.

* **Polling interval:** how often values are read (seconds).
* **Measurement / table:** name in the database, default is the connection name.
* **Tags:** additional attributes, e.g. `site=basement, plant=pv`.
* **Write to:** tick databases. Nothing ticked = all active databases.
* **Write:** *every poll* or *only on change*, see [Writing and buffer](writing.md).

## 4. Choose variables

* **Search variables** reads what the device offers (PLC symbol table, Modbus device template, MQTT topics, KNX group addresses …). Tick and *Add selected*.
* Or **+ Variable** and enter the address manually.
* **Factor / offset:** stored value = `value × factor + offset` (e.g. factor `0.001` for Wh → kWh).
* Mark meter readings as [meters](meters.md) to get consumption bars.

## 5. Test and start

**Test connection** checks address, reachability, port and protocol step by step and reads all variables once without writing (see [Connection test and diagnostics](diagnostics.md)). Then **Start**. The list shows every value live.

### Connection status

| Status | Meaning |
|---|---|
| **connected** | all variables deliver values |
| **Warning** | connection is up, single variables deliver nothing (e.g. wrong address). They are marked red, the reason is shown below the name. Other values are written. |
| **Error** | device not reachable. The collector keeps retrying. |
| **stopped** | connection not started |

At the top right the **Databases** badge shows the state of all databases, values written and buffer level.

## 6. View

**History** tab: tick variables, choose a time range. See [History and views](history.md).
