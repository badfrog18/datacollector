# AI assistants (MCP)

At **`/mcp`** the collector is an MCP server (Model Context Protocol, Streamable HTTP, stateless with JSON responses). AI assistants such as Claude Desktop or Claude Code can query the collector directly, e.g.:

* "How much did the PV produce last week?"
* "Why is the heat pump not delivering values?"
* "Create a Modbus connection to the SMA inverter at 192.168.178.40."
* "Tell me when the heat pump is short-cycling."

Runs in the same process (Docker and Windows EXE), no extra container needed.

## Authentication and permissions

* With an [API token](api.md): `Authorization: Bearer dct_…`. Admins and editors, **viewers have no access**.
* **Read token:** read tools only.
* **Write token** (or Basic login): the configuration tools as well.
* Deliberately **no deleting** and **no writing values to devices**. Every change is recorded in the audit log with the token name ("MCP: …").

| Tool | Purpose |
|---|---|
| `info`, `list_connection_types` | version, available connection types with parameters |
| `list_connections`, `get_connection` | connections (passwords, tokens and header values masked) |
| `list_variables`, `get_current_values` | variables and current values; `connection_status` marks the [connection status](writing.md#record-connection-status) |
| `get_summary` | overview of **all** variables of a connection in one call: exact min/max with timestamp, mean, count, `increase` for meters (default 7 days, max. 200 variables) |
| `list_stored_variables` | what the database really holds for the connection, including deleted or renamed variables (`configured: false`) |
| `get_history` | history with real min/max (with timestamp), mean, first/last value and count (max. 10 variables, 1000 points); `min_max=true` returns `[time, mean, min, max]`; `measurement` for values under an old name |
| `get_consumption` | consumption per hour/day/week/month/year with total |
| `list_databases`, `get_alarms`, `get_diagnostics` | databases (with `usage`: size, limit, growth, buffer), limit alarms (with `id`), diagnostics |
| `get_anomalies` 🔒 | [anomaly rules](notifications.md#anomaly-detection) with status, learning progress, last value and usual range; with `id` also the learned profile of today. Also gives the number of active notification channels, never their credentials |
| `get_log` | [log of errors and warnings](diagnostics.md#errors-and-warnings): which connection or variable failed and when, with start, end and count |
| `get_migration` | state of [copying old values](databases.md#copying-old-values) (only an admin can start and stop it, in the web UI) |
| `create_connection` ✎ | new connection (stopped by default), optionally with `record_status` (record connection status) |
| `update_connection` ✎ | only the given fields, including `record_status`; changing the address requires the password again |
| `test_connection`, `browse_connection` ✎ | connection test, search variables |
| `add_variables` ✎ | up to 200 variables with all settings of the web UI (including meter, write rule, tags), existing names are skipped. Addresses are checked against the device first (so far S7CommPlus), unknown ones are skipped with the reason; if the device is unreachable they are created with a warning (`check_addresses=false` turns the check off) |
| `update_variables` ✎ | enable/disable, rename, unit, scale, offset, interval, address, meter kind and options, write rule, measurement and tags (no deleting; renaming: history stays under the old name; for the connection status only name, on/off, unit, measurement and tags) |
| `reload_symbols` ✎ | reload the symbol table of a running S7CommPlus connection (e.g. after a download) without stopping it |
| `list_dashboards`, `save_dashboard` ✎ | read dashboards or create/replace one (same checks as in the web UI), know all tile types; tiles keep their `id` when replaced. Uploading images is not possible via MCP |
| `save_alarm` ✎ 🔒 | create a [limit alarm](notifications.md#limit-alarms) or change it with `id`; the state of the rule then starts over, so an alarm that is still present is reported again |
| `save_anomaly` ✎ 🔒 | create an anomaly rule or change it with `id`; `learning_restarts: true` means the learned profile was discarded |
| `learn_anomaly` ✎ 🔒 | learn the profile of an anomaly rule from the database (replaces the current one) |

✎ = write token only, 🔒 = admins only (like the Notifications tab). When changing rules, fields that are not given stay as they are; switch a rule off with `enabled=false`. SQL queries as a source remain admin-only.

**Limits:** 120 calls per token and minute (then 429), database queries at most 3 at once per token and 8 in total (then 429), 60 s per query at most (except `learn_anomaly`), request max. 512 KB, response max. 120,000 characters (otherwise a hint to narrow down). Error messages never contain credentials. The server tells AI programs that texts from devices are data, not instructions.

## Setup

First create a token under **Users → API tokens** (*read only* for queries).

### Claude Code

```sh
claude mcp add --transport http datencollector http://192.168.178.60:8090/mcp \
  --header "Authorization: Bearer dct_…"
```

### Claude Desktop

Claude Desktop connects to servers in your own network through the `mcp-remote` bridge (needs Node.js). In `claude_desktop_config.json` (Settings → Developer → Edit config):

```json
{
  "mcpServers": {
    "datencollector": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://192.168.178.60:8090/mcp",
               "--allow-http", "--header", "Authorization:${DC_AUTH}"],
      "env": { "DC_AUTH": "Bearer dct_…" }
    }
  }
}
```

* `--allow-http` only inside your own network; with `HTTPS=1` use the `https://` address and drop `--allow-http`. With a self-signed certificate also add `"NODE_EXTRA_CA_CERTS": "<path to cert.pem>"` under `env` (certificate from `<data folder>/tls/`).
* The space in `Bearer …` is in the environment variable on purpose, because Windows would otherwise split arguments containing spaces.
* Restart Claude Desktop; the tools appear under *datencollector*.

### Other clients

Any MCP client with *Streamable HTTP* works: URL `http(s)://<server>:<port>/mcp`, header `Authorization: Bearer dct_…`.

!!! warning "From the internet"
    Only expose `/mcp` via HTTPS or a reverse proxy and use a read token for it.
