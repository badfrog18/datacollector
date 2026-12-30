# Security

* **Login always on**, roles are checked by the server on every request ([Users](users.md)).
* The interface never shows **passwords, tokens and header values** of devices and databases. If the address, port or encryption of a connection changes, the password must be entered again – so nobody can redirect a connection to their own machine and have the password sent there. The same applies to the "Additional headers" of HTTP connections: values are shown as `********` (names stay visible), also in `GET /api/connections`.
* The password must also be entered again when the connection or database type is changed. Credentials inside addresses and in the body of an HTTP connection are masked like passwords.
* **Export** contains no passwords, tokens or HTTP headers.
* **Configuration backups**, on the other hand, contain passwords/tokens and password hashes (without sessions) so that a restore is complete. Only admins can download, upload and restore them; files are 0600, the folder 0700. Uploaded files are checked before restoring (SQLite, integrity, tables, no triggers/views, version). See [Configuration backup](backup.md).
* **API tokens** ([REST API](api.md), [MCP](mcp.md)): stored only as SHA-256, never more rights than their user, scope *read only* or *read and change*, with expiry and revocable. Blocked with a token: managing users/tokens, domain login, own password, and downloading, uploading, restoring backups and backup settings. Read tokens cannot trigger tests, browsing or ETS import. Wrong tokens do not lock an address (too long to guess).
* **Domain users:** sessions have an absolute limit (default 12 h) and are re-checked against the directory every 15 min via the service account; blocked, expired or removed-from-group accounts lose their session and API tokens. If the domain is unreachable a grace period (24 h) applies, then they are blocked ([Users](users.md)).
* **Login:** the answer does not reveal whether a user exists or is disabled; parallel attempts do not get around the lock.
* **MCP** (`/mcp`): no deleting, no writing to devices, 120 calls per token and minute, responses without credentials.
* **Logs:** passwords and tokens in addresses are removed before saving; the audit log, its export and log retention are for admins only ([Diagnostics](diagnostics.md#errors-and-warnings)).
* **Request size limited:** login and initial setup at most 64 KB and only with `Content-Length`, viewers 1 MB, file uploads 70 MB, all other calls 16 MB; bytes are counted while reading, even without a length header. Responses from devices are limited too (32 MB per response).
* **`/health`** returns only the overall state without login; details and `/metrics` only with a token and without addresses, error texts or credentials ([health check](monitoring.md)).
* **Additional backup destination:** backups AES-256 encrypted by default, passphrase never in the log or the interface ([configuration backup](backup.md)).
* **Formulas** are evaluated by an own parser, never with `eval` – no code can be executed through a formula.
* **Connection test/diagnostics:** admin and editor only; ping runs without a shell and only with a validated IP address, passwords in error messages are masked.
* **CSRF protection** (custom header + origin check), security headers (CSP, `X-Frame-Options`), optional `ALLOWED_HOSTS`. Over HTTPS (direct or via reverse proxy with `X-Forwarded-Proto: https`) also `Strict-Transport-Security` (HSTS, 1 year).
* **HTTPS:** Docker/Pi with `HTTPS=1` (self-signed certificate in `<data folder>/tls/`, fingerprint in the log) or your own certificate with `TLS_CERT`/`TLS_KEY`. Windows: tick *HTTPS* for web access. For access from the internet put a reverse proxy in front (e.g. Nginx Proxy Manager, SWAG).
* **Docker** runs as `PUID`/`PGID` (default 99/100), not as root. Passed-through USB devices get the required group automatically.
* **File permissions:** configuration and buffer are readable only by the collector. The Windows service restricts its data folder to *SYSTEM and Administrators only*.
* **Windows service account:** ideally a gMSA or a dedicated service account with minimal rights; do not give the password on the command line.
* **TLS verification:** HTTP sources verify certificates; S7CommPlus remembers the PLC certificate; PostgreSQL, TimescaleDB, SQL Server and MariaDB/MySQL with `verify-full`; without this check a machine on the network could pose as the server and, with SQL Server and MariaDB/MySQL, capture the password; OPC UA with encryption remembers the server certificate; MQTT and LDAP with your own CA.
* **SQL as a source:** read queries only, admins only, use a read-only user.
* **KNX:** nothing is ever written to the bus. ETS files are only read, not stored.
* **Language files** are pure data and are never inserted as HTML.
* Dependabot checks dependencies weekly; GitHub Actions are pinned to fixed commit SHAs.

Please report security issues as a GitHub issue without details.
