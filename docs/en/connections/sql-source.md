# SQL as a source

MSSQL, MariaDB and PostgreSQL can also be created as a **connection** (source): each variable is a `SELECT` query, and the first row is read (several columns = several fields).

* Only a single read query is allowed (`SELECT`/`WITH`, no `;`, no commands like `EXEC`, `INTO`, `DELETE`). PostgreSQL and MariaDB are additionally connected in read-only mode, and the transaction is always rolled back.
* Still, **use a database user with read-only rights** (MSSQL e.g. `db_datareader`) – the check is only a safeguard against mistakes.
* Only an **admin** can create and change SQL sources.
* **Search variables** (shows all tables and columns) is admin-only too.
* Queries that cannot be read unambiguously are rejected, e.g. `\'` inside strings with MariaDB/MySQL (write `''` instead).
* **TLS:** *SSL* `verify-full` checks certificate and server name. If the server requests the password in clear text, the collector only connects with a verified certificate (PostgreSQL: `verify-ca`/`verify-full`, MariaDB/MySQL: `verify-full`).

Example: `SELECT TOP 1 temperature, pressure FROM plant ORDER BY time DESC` returns the fields `<name>.temperature` and `<name>.pressure`.

## Settings

<!-- AUTO:conn:mssql -->
**Microsoft SQL Server** – Reads values via SQL query from MSSQL (driver: pymssql/FreeTDS).

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| Server (required) |  |  |
| Port | `1433` |  |
| Database (required) |  |  |
| Users |  |  |
| Password |  | 🔒 never shown or exported |
| Instance name |  | Only for a named instance without fixed port, e.g. SQLEXPRESS |
| Login | `SQL Server login` | Windows: only if the collector runs on Windows. 'Account of the service' = integrated login without password. · Options: `SQL Server login`, `Windows (account of the program/service)`, `Windows user (DOMAIN\user)` |
| SSL | `prefer` | prefer = encrypted as far as the server offers it by itself; require = encrypted only; verify-full = also check certificate and server name (recommended) · Options: `prefer`, `require`, `verify-full` |
| CA certificate (file) |  | PEM file in the data folder, only for verify-full with your own CA |
| Timeout (s) | `10` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| SQL query (required) |  | Read only (SELECT, one query). Use a database user with read rights only (e.g. db_datareader)! The first row is evaluated; several columns = several fields. Example: SELECT TOP 1 leistung, temperatur FROM messwerte ORDER BY zeit DESC |
<!-- /AUTO -->

<!-- AUTO:conn:mariadb -->
**MariaDB / MySQL** – Reads values via SQL query from MariaDB or MySQL (driver: PyMySQL).

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| Server (required) |  |  |
| Port | `3306` |  |
| Database (required) |  |  |
| Users (required) |  |  |
| Password |  | 🔒 never shown or exported |
| SSL | `prefer` | prefer = encrypted as far as the server offers it by itself; require = encrypted only; verify-full = also check certificate and server name (recommended) · Options: `prefer`, `require`, `verify-full` |
| CA certificate (file) |  | PEM file in the data folder, only for verify-full with your own CA |
| Timeout (s) | `10` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| SQL query (required) |  | Read only (SELECT, one query). Use a database user with read rights only (e.g. db_datareader)! The first row is evaluated; several columns = several fields. Example: SELECT TOP 1 leistung, temperatur FROM messwerte ORDER BY zeit DESC |
<!-- /AUTO -->

<!-- AUTO:conn:postgres -->
**PostgreSQL** – Reads values via SQL query from PostgreSQL (driver: psycopg 3).

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| Server (required) |  |  |
| Port | `5432` |  |
| Database (required) |  |  |
| Users (required) |  |  |
| Password |  | 🔒 never shown or exported |
| SSL | `prefer` | verify-full = verify certificate and server name (recommended, specify CA file if needed) · Options: `disable`, `prefer`, `require`, `verify-ca`, `verify-full` |
| CA certificate (file) |  | Path to the PEM file, only needed for verify-ca/verify-full if not publicly signed |
| Timeout (s) | `10` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| SQL query (required) |  | Read only (SELECT, one query). Use a database user with read rights only (e.g. db_datareader)! The first row is evaluated; several columns = several fields. Example: SELECT TOP 1 leistung, temperatur FROM messwerte ORDER BY zeit DESC |
<!-- /AUTO -->
