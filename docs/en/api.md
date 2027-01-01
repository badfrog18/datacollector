# REST API and API tokens

For scripts, n8n, Node-RED, Home Assistant and your own evaluations. The stable, **read-only** API lives under `/api/v1`; fields there are only added, never renamed.

## API tokens

Tab **Users → API tokens** (admins only):

* Per token: name, **user**, scope **read only** or **read and change**, expiry 30/90/365 days or unlimited. Can be revoked at any time; the list shows *last used* with IP.
* The token (`dct_…`, 256 bit) is shown **only once**; only its SHA-256 is stored.
* A token never has more rights than its user. Locked or deleted user = token invalid immediately. **Viewer** tokens (for the [Android app](android.md)) work like their session: only released dashboards and views, not `/api/v1`.
* Send `Authorization: Bearer dct_…`. Also works for the internal API (`/api/…`), for [`/mcp`](mcp.md) and for [`/health?details=1` and `/metrics`](monitoring.md).
* Tokens of domain (AD) users stop working as soon as the account is blocked or removed in the domain ([Users](users.md)).
* **Blocked** with a token: managing tokens and users, domain login, own password, downloading/uploading/restoring/deleting backups and backup settings.
* **Read tokens** may only POST to history, consumption, views, dashboard sparklines, report rendering, downsampling preview, preview of copying old values (admins only) and `/mcp`. Tests, browsing and ETS import need a write token.
* Changes made with a token are recorded in the audit log with the token name. Wrong tokens do not lock an address (a token is too long to guess). Tokens revoked in the meantime stay invalid after restoring a backup.

HTTP Basic (`-u user:password`) for scripts keeps working.

## Endpoints `/api/v1`

| Endpoint | Content |
|---|---|
| `GET /api/v1/info` | version, authenticated user, token scope |
| `GET /api/v1/connections` | connections with state; `record_status` = the [connection status](writing.md#record-connection-status) is recorded |
| `GET /api/v1/variables?connection=…` | variables (all or of one connection); `connection_status` = this variable is the connection status |
| `GET /api/v1/values?connection=…&variable=…` | current values with unit and timestamp (`variable` repeatable) |
| `GET /api/v1/values/{id}` | current value of one variable |
| `GET /api/v1/alarms` | open limit alarms, anomalies and faults (connection, database, buffer, database almost full, backup) with stable key and start time; error texts masked |
| `GET /api/v1/targets` | databases (without credentials), with `usage`: size, limit, growth, `buffer_mb`, `buffer_limit_mb`, `buffer_disk_limited` |
| `GET /api/v1/log` | [log of errors and warnings](diagnostics.md#errors-and-warnings), newest first. Filters: `kind` (`connection`/`database`/`program`), `connection`, `variable`, `level` (`error`/`warning`/`info`), `search`, `start`, `end`, `active=true`, `limit` (default 100, max. 1000) |
| `GET /api/v1/migration` | state of [copying old values](databases.md#copying-old-values): `status`, `pct`, `source`, `target`, `position`, `written`, `existing`, `rejected`, `error` |
| `GET /api/v1/history?connection=…&variable=…&start=…&end=…&points=800` | history from InfluxDB/SQL, averaged per step (max. 20 variables) |
| `GET /api/v1/history?…&agg=minmax` | additionally real min/max and count per step plus `stats` over the whole range; `measurement=` for values under an old measurement name |
| `GET /api/v1/summary?connection=…&start=…&end=…` | all variables of a connection: min/max with timestamp, mean, count, `increase` (meters), `on_change` (default 7 days, max. 200 variables) |
| `GET /api/v1/stored?connection=…` | variables stored for the connection in the database, including deleted/renamed ones (`configured: false`) |
| `GET /api/v1/consumption?connection=…&variable=…&period=tag` | consumption per `stunde`/`tag`/`woche`/`monat`/`jahr` (hour/day/week/month/year) from meter readings (max. 8 meters) |

Database queries (`history`, `summary`, `stored`, `consumption`): at most 120 per token and minute (then 429), at most 3 at the same time per token and 8 in total (above that it waits up to 20 s, then 429 with `Retry-After`); one query may take 60 s at most (then 504). All endpoints are read-only.

**Interface limits:** requests at most 16 MB, 1 MB for viewers, file uploads (backup, import, ETS) 70 MB; above that 413. At most 20,000 variables and 10,000 connections per bulk call (otherwise 422), at most 1,000 saved views. Tests and searches: 8 at once, 16 waiting, then 429 with `Retry-After`.

Scripts with a write token switch the connection status with the field `record_status` of the internal connection endpoints (`/api/connections`, also in the bulk call); if it is omitted, it stays unchanged.

Web UI (dashboards, not under `/api/v1`): `GET /api/changelog` returns the changes of the running version (editor and admin), `POST /api/dashboards/images` uploads a plant image (write token).

Also outside `/api/v1`, for scripts: `GET /api/log/export?format=xml|txt` (admin and editor), `GET /api/audit/export?format=xml|txt` and `GET`/`PUT /api/log/settings` (admins only; `PUT` with a write token).

Connection by name or id. Times as Unix seconds/milliseconds, ISO 8601 (without zone = local time), `now` or relative (`-24h`, `-7d`). Without `target`, `history`/`consumption` use the first database with history of that connection.

Example:

```sh
curl -H "Authorization: Bearer dct_…" \
  "http://192.168.178.60:8090/api/v1/values?connection=Fronius&variable=PAC"
```

**n8n:** node *HTTP Request*, authentication *Generic → Header Auth*, name `Authorization`, value `Bearer dct_…`.

## OpenAPI documentation

At **`/api-docs`** (Swagger UI, served locally, login required; `/docs` redirects there) you can try every endpoint. The schema is at `/api/v1/openapi.json`, with examples for curl and n8n.

!!! tip "From the internet"
    Only send tokens over HTTPS. For access from outside put a reverse proxy with TLS in front (see [Security](security.md)).
