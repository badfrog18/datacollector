# Notifications

Tab **Notifications**: create channels and check them with *Test*.

| Channel | What you need |
|---|---|
| Email (SMTP) | server, port, user, password, sender, recipient |
| Pushover | user key and app token |
| Telegram | bot token (via @BotFather) and chat ID |
| ntfy | server (e.g. `https://ntfy.sh`) and topic |
| Gotify | server URL and app token |
| Discord | webhook URL |
| Apprise URL | any [Apprise URL](https://github.com/caronc/apprise/wiki) (over 100 services) |

## When is a notification sent?

* A **started connection** or **active database** has been failing for longer than the set time (default 5 min). Short glitches that recover by themselves trigger nothing.
* A **buffer** is above the warning threshold.
* A **database is almost full** (fill level adjustable in the Notifications tab, default 90 %, 0 = off), with estimate and all-clear. Applies with a fixed limit: SQL Server and free disk space for the internal database; its configured maximum size does not alert because the oldest values are deleted by design there.
* **Storage space in the data folder** is low (less than twice the buffer reserve).
* A **new version** is available (if the update check is on).
* The **automatic configuration backup** failed ([Backup](backup.md)).
* A **limit alarm** or an **anomaly** comes or goes (see below).
* Optional: a **reminder** every x hours while the fault lasts, and an **all-clear** once it works again.

The **language of the messages** is set in the same tab, independently of the interface language.

## Limit alarms

In the same tab under **Limit alarms**, create rules per variable (**New rule**, at most 200):

| Condition | Example |
|---|---|
| *above* / *below* | tank temperature above 85 °C |
| *equal* / *not equal* (number or text) | status not equal "OK" |
| *no new value for X min* | meter stopped delivering |

* **Hysteresis:** the alarm clears only when the value has left the limit by this amount (prevents flapping).
* **Delay:** the condition must be present for this many minutes without interruption.
* **Time window** (optional, HH:MM–HH:MM, also across midnight): e.g. "PV below 50 W between 10:00 and 16:00 for 30 min".
* Messages go to the channels above when the alarm **comes** and – with *all-clear* – when it **goes**, in between only as reminders at the set interval.
* Open alarms survive a restart without duplicate messages. Stopped connections do not trigger limit alarms; connection monitoring covers those.
* The table shows the state of each rule (*ok*, *delayed*, *alarm*, *no value*) and the last value.
* Export/import includes the rules; variables are matched by connection and variable name.
* Only admins can create and change them, also via [MCP](mcp.md) with `save_alarm` (write token).

Variables from [formulas](connections/formula.md) can be monitored too, e.g. a temperature difference.

## Anomaly detection

Fixed limits do not fit when "normal" depends on time of day and weekday (night consumption, PV yield, heat pump). Under **Anomaly detection** (same tab, **New rule**, at most 50, every rule is opt-in) the collector learns a **daily profile** per variable and reports unusual curves through the channels above. No AI or ML libraries: for each time slot the median and spread (MAD) of the last days are calculated, so the profile follows the seasons.

| Type | measures | Example |
|---|---|---|
| **Curve** | mean per slot (15, 30 or 60 min) | base load at night far too high |
| **Switching cycles** | switch-ons per slot (60, 120 or 240 min); "on" = value above the *on threshold* (bool: true) | heat pump short-cycling |

* **Profile:** every day the same, weekday/weekend, or per weekday. Public holidays count as weekdays.
* **Reference variable** (*Curve* only, optional): the rule learns value ÷ reference, e.g. PV power ÷ irradiation or string A ÷ string B, so overcast days raise no alarm. Slots where the reference is below *Reference at least* (e.g. at night) are ignored.
* **Report when:** too high, too low or both. **Sensitivity:** threshold as a multiple of the usual spread (low 6, normal 4, high 3). **Minimum deviation:** automatic or a fixed value; smaller deviations are never reported.
* **Slots in a row** (default 2): this many unusual slots in a row before a message. **All-clear** only when the value is below 75 % of the threshold; reminders at the interval of the general setting. Optional **time window** as for limit alarms (learning continues around the clock).
* **Learning days** (default 28, 7–120): older values are forgotten. **Minimum count per slot** (default 5): this many days (weeks for "per weekday") each slot needs before the rule reports. During the **learning phase** it reports nothing; the learning progress is shown in the list.
* Slots with too few values (connection stopped, gap) count neither for reporting nor for learning.
* **Profile view** per rule: usual value and no-alarm range per slot, plus today's slots (unusual ones in red).
* **Learn from database** (InfluxDB or SQL with history) replaces the profile with the last learning days; the rule is armed immediately. Switching cycles are counted from one-minute values, shorter cycles are lost. **Relearn** discards the profile.
* If variable, type, reference, on threshold, slot or profile change, the learning phase restarts automatically.
* The learned profile and open messages survive restarts. Export/import includes the rules (variables by name) but not the learned profile.
* Admins only. Via [MCP](mcp.md), `get_anomalies` reads the rules, `save_anomaly` and `learn_anomaly` write them (write token of an admin).
