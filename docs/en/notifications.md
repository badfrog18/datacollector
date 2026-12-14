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
* A **new version** is available (if the update check is on).
* The **automatic configuration backup** failed ([Backup](backup.md)).
* A **limit alarm** comes or goes (see below).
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

Variables from [formulas](connections/formula.md) can be monitored too, e.g. a temperature difference.
