# Dashboard and app (PWA)

Page **`/dashboard`** (tab **Dashboard** in settings and history): freely arranged tiles with current values, also on the phone.

## Tiles

| Type | Shows |
|---|---|
| **Value** | large value with unit and timestamp |
| **Gauge** | half-circle gauge with min/max |
| **Sparkline** | trend line over 15 min to 7 days from the selected database |
| **Energy flow** | PV, grid, battery (with charge level), house and wallbox with arrows in flow direction; sign reversible per value, house consumption computed from the balance if no variable is given |
| **Consumption bars** | per hour, day, week, month or year, 1–60 bars, automatic or fixed scale, optionally with the equally long period before (meters: consumption, others: mean) |
| **Multiple curves** | up to 6 variables in one chart with legend and current value |
| **State timeline** | up to 8 rows over 15 min to 30 days with run time and number of starts, adjustable switching threshold. If switching happens within one grid step (period/480, 5 min at most), run time is proportional (≈) and starts are a minimum (≥); missing values stay hatched |
| **Heatmap** | mean per weekday and hour over 1–12 weeks |
| **Fill level**, **Status lamp** | level bar; lamp with adjustable colours, texts and inversion |
| **Open alarms** | only variables of the dashboard or all; viewers do not see fault texts |
| **Plant image with values** | your own image (PNG, JPEG, WebP, GIF, SVG, max. 2 MB each, 20 images, 20 MB in total) with values placed by tapping |

* Per tile: title, width 1–4, height 1–3, decimals, warning limits *below*/*above* (the tile changes colour; gauge and sparkline also show a mark or band).
* Values come every 5 s directly from the connections (no database needed), sparklines every minute. Background tabs do not poll.
* State per tile: *stale* (older than 3 read intervals, at least 60 s), *error*, *connection stopped*, *variable not found*.
* **Arranging:** in edit mode drag tiles with the mouse or use ◀ ▶ (phone). The grid adapts the number of columns to the width (phone: 2 columns).
* The new tile types (except value/gauge/alarms/status) read from a database with history, including the internal one. Database queries of a dashboard run one after another; all database values of a dashboard are shared by all viewers for 30 s (errors 10 s), bars, heatmap and timeline are cached for 1–30 min. Measured with 30 such tiles and 85 days of data: InfluxDB (14 M values) 3.8 s on first call, then 0.3 s; PostgreSQL (4.4 M) 5.7 s, then 0.9 s.
* Images: SVG with scripts, links, external references or DOCTYPE is rejected and served with CSP `sandbox`; viewers only reach images of shared dashboards. Unused images are deleted after one day; images are part of backup and export. Upload via the web UI or `POST /api/dashboards/images` (write token), **not via MCP**.
* The periods 12 h, 2, 3 and 30 days are also available for sparklines.
* Several dashboards* Several dashboards (up to 50 with 60 tiles each). Tiles refer to connection and variable names; configuration export/import includes the dashboards.

## Permissions

Admins and editors create and edit dashboards. Viewers see dashboards with **Visible to viewers** (on by default).

## Install as an app (PWA)

The collector ships a web app manifest (starts at `/dashboard`) and a service worker that caches only the interface – never measurements or `/api`.

* Installing only works over **HTTPS** (`HTTPS=1`, own certificate or reverse proxy) or on `localhost`. Over `http://<IP>` browsers only offer a shortcut.
* Android/Chrome: menu → *Install app*. iOS/Safari: Share → *Add to Home Screen*.
* Alternatively the [Android app](android.md): works over `http://` in the LAN too, with widget and alarm notifications.
* With a self-signed certificate the certificate must be installed as trusted on the device, otherwise browsers refuse to install.
