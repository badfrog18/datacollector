# Android app

Native Android app (Kotlin, **no Google services**) for the dashboard, views, the web UI, a **home screen widget** and **alarm notifications**. Android 8 (API 26) or newer.

!!! note "Test status"
    The app has been built and checked in an emulator and by CI, but not yet tested on real devices. Feedback is welcome.

## Install

The app is distributed as an APK, not through a store:

* **Signed APK:** `Datencollector-Android.apk` (with `.sha256`) is attached to the [GitHub release](https://github.com/badfrog18/datacollector/releases) of the version. Download, compare the checksum, open it on the phone and allow "install from this source". Updates signed with the same key install over the old version.
* **Debug APK:** `Datencollector-Android-debug.apk` from the build artifacts of the GitHub Action `android.yml`. Own signature and package name `….debug`, can be installed side by side, for testing only. If you build it yourself, add the secrets `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` and `ANDROID_KEY_PASSWORD` to your fork; without them no signed APK is produced.

## Pairing

1. In the web UI create a token under **Users → API tokens**. Right after that a **QR code** (`datacollector://pair?url=…&token=…`) appears. The address in the dialog can be edited (e.g. the LAN address instead of `localhost`); without HTTPS a warning is shown. The QR code is generated in the browser only.
2. In the app tap **Scan QR code**, or enter address and token (`dct_…`) by hand.
3. The app tests the connection and stores the token **AES-GCM-encrypted** with a key in the Android Keystore (excluded from Android backup). An existing pairing is only replaced after confirmation. For `http://` with a non-private address the app warns.

**Note:** the token and QR code are shown only once. They disappear with "Done, hide", on tab change, or after first use (app paired); create a new token if needed.

The token has the rights of its user; "read only" is enough, preferably a viewer's (unless you need alarms). Without HTTPS pair only inside the LAN or over a VPN. A pairing link (`datacollector://pair…`) always asks with the target address. **Viewer tokens** show the dashboards and views released for viewers, **admin/editor** tokens additionally allow alarm notifications. When unpairing, please also revoke the token in the web UI. A token that became invalid (revoked, expired, user blocked) shows "Pairing no longer valid".

## Dashboard, views, web UI

The app shows the web UI in a WebView with the sections *Dashboard*, *Views* and *Web UI*, also over `http://` in the LAN. Sign-in uses the cookie `dc_app` (HttpOnly, only for the paired host); "Sign out" is hidden. Browser rules apply (changes only with `X-DC` and a matching origin). Downloads do not work in the app, use the browser.

## Widget

The **Datencollector values** widget shows 1–4 tiles of a dashboard with unit. Pick dashboard and values when placing it. It also shows state: *stale*, *error*, the **last known value** during an outage, and *offline* or *token invalid*. The widget uses `/api/dashboards/{id}/live`, which viewers may use too.

## Alarms

Under **Settings → Alarms** (admin or editor token only) the app polls the server in the background (WorkManager, only with network) and reports new limit alarms, anomalies and faults (connection, database, buffer, backup) via [`GET /api/v1/alarms`](api.md).

* Interval **15 / 30 / 60 / 180 min**. Android allows 15 min at the fastest and battery saving may delay it; *Check now* triggers a poll.
* **"Server unreachable"** is reported after a configurable time so an outage of the collector does not go unnoticed.
* Notifications need the Android permission; without it alarms stay off.

### Instant push with ntfy

Background polling is never instant. For immediate messages without Google: install the **ntfy** app (F-Droid or Play Store), subscribe to a hard-to-guess topic and create a channel of type *ntfy* with the same server and topic under [Notifications](notifications.md) in the collector.

## Security

* The token is stored only encrypted in the Keystore, `allowBackup=false`.
* Android cannot allow cleartext HTTP per user host, so it is allowed globally; the app only talks to the paired host. Outside your own network use HTTPS or a VPN ([Security](security.md)).
* The token has at most the rights of its user and can be revoked at any time.
