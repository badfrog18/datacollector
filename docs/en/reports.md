# Consumption reports

Tab **Reports**: daily, weekly, monthly or yearly report from a database with history (InfluxDB or SQL) as **PDF** and/or **CSV** – download it or send it on a schedule via notifications.

## Content

* **Meter variables** (⚡): consumption per hour/day/month from the cleaned meter reading (like *History → Consumption per …*), total and meter reading at start and end.
* **Other variables:** Ø (mean of hourly means), minimum and maximum.
* **PDF:** summary, bar chart per meter and table. Umlauts and all 8 languages (DejaVu font included).
* **CSV:** semicolon and decimal comma (English: comma and point), UTF-8 with BOM for Excel.
* Period boundaries in local time (`TZ`), also across DST changes (days with 23/25 hours).
* Up to 12 variables per report, 50 reports.

## Download

For the **last completed**, the **current** or a chosen period ("with date": the period containing that day). Admins and editors; from the dialog also as a preview without saving.

## Scheduled sending

Admins only. After the period ends, at the configured hour (daily, Mondays, on the 1st of the month or on 1 January), to all or selected [notification channels](notifications.md):

* E-mail, Telegram, ntfy, Pushover and Discord receive the PDF/CSV as an **attachment**, other channels only the summary as text.
* Language selectable (default: language of the notifications).
* New or changed schedules do not send old periods.
* Failures (e.g. database unreachable) are retried after 15 min, 1 h and then every 6 h until the next period is due. Errors are shown in the list and in the log.
* **Send** sends the report immediately.

Configuration export/import includes the reports (variables matched by connection and variable name).
