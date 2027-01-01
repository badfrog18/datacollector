# History and views

![History](../img/history.png)

## History

Tab **History**: choose a database, tick up to 8 variables on the left, choose a time range (1 h … 5 years).

* Values come directly from the selected database (InfluxDB, SQL Server, MariaDB, PostgreSQL, TimescaleDB or the internal database) and are averaged to about 1 point per screen pixel – even a year loads quickly.
* **Zoom:** drag an area with the mouse, double-click = back. Hovering shows a box with time and values.
* **Gaps:** *Show gaps automatically* (default) follows the cycle of each variable: the line is broken when three reads are missing, at the earliest after 5 s. With *only on change* also not before twice *write at the latest*. Without a fixed cycle the line stays connected: *only on change* without a forced write, *Record only if*, MQTT and KNX connections that deliver only new messages or telegrams.
  * Or choose *Always connect values* or *Show gap from 1 min / 15 min / 1 h / 6 h*. These follow the cycle too: variables polled less often only show a gap when a value is really missing. Without a fixed cycle a gap appears from 15 min at the earliest. The browser remembers your choice.
  * On long time ranges a gap only becomes visible from two grid steps on, so zoom in. The spacing of [downsampled](retention.md) old values does not count as a gap.
  * Whether the device or the database was down is shown by the [connection status](writing.md#record-connection-status).
* *Each variable its own chart* (default) or all in one.
* **CSV** exports the data shown; *Auto refresh* reloads every 15 s.
* **Variable list:** long names are shown in full (wrapped at `_` and `.`, full name as tooltip). Variables with a common prefix (part before the last dot, e.g. DB name) are grouped under a sub-heading. Connections and prefix groups can be expanded and collapsed (*Expand all*/*Collapse all*), and the sidebar can be widened at its lower right corner; the browser remembers both.
* **Unit:** y-axis, legend and tooltip show the [unit of the variable](writing.md#unit-per-variable).
* **Display "Consumption per …"** shows meter readings as bars, see [Meters](meters.md).

## Preset views (for viewers)

In tab **History** choose database and variables and click **Save as view …**: name, default time range, display (line or consumption per …), one or more charts. Share *with all viewers* or only selected ones. Use *– Load view –* to open, change or delete a view.

Viewers log in with a browser and land on **`/ansicht`**: shared views on the left, charts on the right. They can only change the **time range** (buttons, *From/to*, zoom), switch on auto refresh and download CSV. They do not see variables, connections or settings; the server only gives them the data of shared views.

Direct link to a view: `http://<server>:8090/ansicht#<no>`.

![Viewer page](../img/viewer.png)
