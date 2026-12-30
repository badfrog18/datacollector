# HTTP/REST (JSON)

Universal adapter for anything that delivers values as JSON over HTTP (inverter APIs, wallboxes, your own scripts).

* **Base URL**, e.g. `http://192.168.178.30/api/v1/data`; method GET or POST (with body); authentication none/Basic/Digest/Bearer token; extra headers (e.g. `X-Api-Key: …`; values are shown as `********` after saving and are kept while the line is unchanged – if the address changes, enter them again).
* Per variable: an optional **path** (appended to the base URL, or a full URL of its own; authentication, extra headers, method and body only apply to the base URL's host – a full URL on another host is fetched via GET without authentication) and a **JSON path** like `data.power` or `sensors[0].value`. If the URL returns only a number, leave the JSON path empty.
* Each distinct URL is fetched only once per cycle. **Search variables** lists all values of the base URL.
* HTTPS certificates are verified; this can be turned off with *Verify TLS certificate: no* (only in your own network).
* The headers `X-Forwarded-For`, `X-Forwarded-Proto` and `Forwarded` are not allowed; the connection reports an error.
* A response may be at most 32 MB unpacked.

## Example

Response of `http://192.168.178.30/api/status`:

```json
{"inverter": {"power": 2310, "temp": 41.5}, "strings": [{"u": 380.2}, {"u": 376.9}]}
```

Variables: `inverter.power`, `inverter.temp`, `strings[0].u`, `strings[1].u`.

## Settings

<!-- AUTO:conn:http_json -->
**HTTP/REST (JSON)** – Universal adapter: fetches a URL and reads values via JSON path. Each different URL is queried only once per cycle.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| Base URL (required) |  | e.g. http://192.168.178.30/api/v1/data |
| Method | `GET` | Options: `GET`, `POST` |
| Body (for POST) |  |  |
| Login | `none` | Options: `none`, `Basic`, `Digest`, `Bearer-Token` |
| Users |  |  |
| Password |  | 🔒 never shown or exported |
| Token |  | 🔒 never shown or exported |
| Additional headers |  | One line per header, e.g. X-Api-Key: abc |
| Verify TLS certificate | `yes` | Options: `yes`, `no` |
| Timeout (s) | `5` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| Path (optional) |  | Appended to the base URL, e.g. /status. Empty = base URL |
| JSON path |  | e.g. data.power or sensors[0].value. Empty = whole response |
| Data type | `auto` | Options: `auto`, `number`, `bool`, `text` |
<!-- /AUTO -->
