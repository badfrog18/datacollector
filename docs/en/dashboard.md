# Dashboard and app (PWA)

Page **`/dashboard`** (tab **Dashboard** in settings and history): freely arranged tiles with current values, also on the phone.

## Tiles

| Type | Shows |
|---|---|
| **Value** | large value with unit and timestamp |
| **Gauge** | half-circle gauge with min/max |
| **Sparkline** | trend line over 15 min to 7 days from the selected database |

* Per tile: title, width 1–4, height 1–3, decimals, warning limits *below*/*above* (the tile changes colour; gauge and sparkline also show a mark or band).
* Values come every 5 s directly from the connections (no database needed), sparklines every minute. Background tabs do not poll.
* State per tile: *stale* (older than 3 read intervals, at least 60 s), *error*, *connection stopped*, *variable not found*.
* **Arranging:** in edit mode drag tiles with the mouse or use ◀ ▶ (phone). The grid adapts the number of columns to the width (phone: 2 columns).
* Several dashboards (up to 50 with 60 tiles each). Tiles refer to connection and variable names; configuration export/import includes the dashboards.

## Permissions

Admins and editors create and edit dashboards. Viewers see dashboards with **Visible to viewers** (on by default).

## Install as an app (PWA)

The collector ships a web app manifest (starts at `/dashboard`) and a service worker that caches only the interface – never measurements or `/api`.

* Installing only works over **HTTPS** (`HTTPS=1`, own certificate or reverse proxy) or on `localhost`. Over `http://<IP>` browsers only offer a shortcut.
* Android/Chrome: menu → *Install app*. iOS/Safari: Share → *Add to Home Screen*.
* Alternatively the [Android app](android.md): works over `http://` in the LAN too, with widget and alarm notifications.
* With a self-signed certificate the certificate must be installed as trusted on the device, otherwise browsers refuse to install.
