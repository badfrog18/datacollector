# Calculated (formula)

Formula variables calculate a new value from the current values of other connections, e.g. self-consumption, the sum of three phases or an efficiency. The result goes through factor/offset, write mode, meters, alarms and into the databases like any other variable.

Create a connection of type **Calculated (formula)**, then enter a formula per variable. The syntax is checked when saving (also for bulk edit and CSV import).

## Examples

| Purpose | Formula |
|---|---|
| Self-consumption | `max(0, [Fronius/PAC] - [Meter/Export])` |
| Sum of three phases | `[Meter/P_L1] + [Meter/P_L2] + [Meter/P_L3]` |
| Average | `avg(T_flow, T_return)` |
| Threshold as 1/0 | `if([Battery/SOC] < 20, 1, 0)` |
| Replace a missing value | `default([Wallbox/Power], 0) + [House/Power]` |

## Syntax

* Numbers `12`, `3.5`, `1e3`; operators `+ - * / % ^` (power), parentheses.
* Comparisons `< <= > >= == !=` return 1 or 0. Text in quotes (`"printing"` or `'printing'`) is only for comparisons (`==`, `!=`, also with text variables), e.g. `if(status == "printing", 1, 0)`.
* Functions: `min(…)`, `max(…)`, `avg(…)`, `abs(x)`, `round(x[, digits])`, `sqrt(x)`, `floor(x)`, `ceil(x)`, `if(condition, then, else)` (evaluates only the chosen branch), `default(x, fallback)`.
* Logic: `and(a, b, …)`, `or(a, b, …)`, `not(x)` return 1 or 0; `and`/`or` evaluate only as far as needed (like `if`). Example: `and(status == "printing", [Printer/Nozzle] > 200)`.
* Time-based: `integral(x)` sums x · hours (trapezoid), e.g. `integral([Fronius/PAC]) / 1000` = kWh from power. `delta(x)` is the change since the last cycle, `delta(x, 3600)` over the last 3600 s. `mean(x, 900)` is the time-weighted average of the last 900 s. The window is a fixed number of seconds (1 s to 31 days). At most 8 time functions per formula.
* The state of `integral`/`delta`/`mean` is saved per variable (every 60 s and on stop) and survives restarts and restore. If you change only the rest of the formula the sum continues; if the argument of `integral()` changes it starts at 0.
* Pauses longer than **Max. gap for integral/delta/mean (s)** (default 300) are not bridged. If the input is missing the sum stands still, `mean()` uses the values available, `delta()` returns no value.
* Time functions only collect values when they are evaluated: prefer `integral(if(condition, x, 0))` over `if(condition, integral(x), …)`. For daily/monthly consumption mark the variable as a meter.
* Variables as a plain name (`PV_Power`) or in square brackets: `[Variable]` or `[Connection/Variable]`. The form with the connection is required when the variable name exists in several connections, and for names with spaces.
* Input values are the displayed values, i.e. after factor/offset and meter clean-up.
* Formulas of the same connection may build on each other; order does not matter, circular references are detected.
* At most 1000 characters per formula. The formula is never executed as program code (own parser, no `eval`).

## When is nothing written?

If an input value is missing, older than **Max. age of input values (s)** (default 120 s, 0 = unlimited), not a number, or a division by 0 occurs, the variable writes nothing in this cycle. The reason is shown next to the value in the list. Use `default(x, fallback)` to use a fallback value instead.

## Settings

<!-- AUTO:conn:formula -->
**Calculated (formula)** – Calculates variables from values of other connections, e.g. self-consumption = PV − feed-in. If a value is missing, outdated or divided by 0, nothing is written.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| Max. age of input values (s) | `120` | Older values count as missing (e.g. device offline). 0 = unlimited |
| Max. gap for integral/delta/mean (s) | `300` | Longer pauses between two values (outage, restart) are not bridged. 0 = unlimited |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Formula (required) |  | e.g. max(0, [Fronius/PAC] - [Meter/FeedIn]). Variables as name or [Connection/Variable]; + - * / % ^ ( ), comparisons, min max avg abs round sqrt floor ceil, if(c, x, y), default(x, fallback) for missing values or division by 0. Time-based: integral(x) = x · hours (W -> Wh), delta(x) or delta(x, seconds), mean(x, seconds) |
<!-- /AUTO -->
