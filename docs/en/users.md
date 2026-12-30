# Users and login

Applies to all versions. The interface is **never reachable without login**; the first admin is created with the setup code ([Getting started](getting-started.md)).

| Role | may |
|---|---|
| **Admin** | everything: connections, variables, databases, notifications, backup, users, domain login |
| **Editor** | connections, variables, history, views, dashboards, downloading reports (no databases, notifications, backup, users, SQL sources) |
| **Viewer** | only shared views under `/ansicht` and shared dashboards, time range freely selectable; no API access (only a token for the [Android app](android.md)) |

* Tab **Users**: create, lock, reset password, change role. Everyone can change their own password (min. 8 characters). Passwords are stored only as a hash (PBKDF2-HMAC-SHA256, 600,000 rounds; older hashes are upgraded automatically at the next login).
* After 5 failed attempts the user name is locked for 5 minutes (20 failed attempts per IP), shared between the login page and HTTP Basic. `DOMAIN\user` and `user@domain` count as `user`; a successful login does not lift the IP lock. The emergency admin is exempt from the per-user-name lock (the per-IP lock applies), so nobody can lock it out. Sessions expire after 12 h without use (`SESSION_HOURS`).
* **Audit log:** logins, failed attempts and every change with user and time (default: last 5000 entries, [configurable](diagnostics.md#log-retention)). The last 300 are shown; **Export XML** and **Export TXT** return all stored entries (admins only, for scripts with an admin token `GET /api/audit/export?format=xml` or `txt`). REST API v1 and MCP do not expose the audit log.
* The last active admin cannot be deleted, locked or demoted.
* **API tokens** for scripts, n8n and AI assistants are created by an admin under **Users → API tokens**, see [REST API and tokens](api.md).
* Scripts can call the API with HTTP Basic (`-u user:password`); in the browser only the login page counts.

## Login with a domain account (Active Directory)

Tab **Users → Login with domain account**:

* **Domain controller** (e.g. `dc01.company.local`), **encryption** LDAPS (636) or STARTTLS (389), **domain** `company.local`, **base DN** `DC=company,DC=local`.
* **AD groups** for admin, editor and viewer (name or DN; nested groups count). Anyone in none of the groups is refused – unless a role is chosen under *Without matching group*. Disabled AD accounts are rejected.
* **Test login** shows role and groups of a user.
* Log in with `user`, `COMPANY\user` or `user@company.local`. Domain users appear in the list after their first login (origin *domain*); the role is taken from the groups on every login.
* Local users keep working (e.g. as a fallback when the domain is not reachable).
* A **service account** is only needed if normal users may not read the directory, for OpenLDAP – and for the **re-check** (see below).

### Sessions and re-check

Without further measures a user disabled in the domain would keep their session and API tokens. Three settings in the same card prevent that:

| Setting | Default | Effect |
|---|---|---|
| **Session at most (h)** | 12 | Domain users must log in again after this time, even while active. 0 = sliding session only. Local users are not affected. |
| **Re-check every (min)** | 15 | Using the service account, the collector checks every domain user with a session or API token: account gone, disabled, expired (`accountExpires`) or in none of the configured groups any more → sessions end, tokens stop working (user list: *blocked (domain)* with reason). 0 = off. |
| **Grace period on outage (h)** | 24 | Domain unreachable: nothing is changed, sessions and tokens stay valid for this long after the last successful check, then they are blocked until the domain answers again. |

* If the account comes back, the next check or login re-enables access; tokens do not have to be recreated. A role change from the groups applies immediately. If the password was changed in the domain after the session started, or reset by a domain admin ("must change password", `pwdLastSet` = 0), the sessions end (tokens stay).
* The re-check searches with the name used at the last login (column `users.ad_login`, created at start; users from v0.25.0 get it at their next login). A custom user filter on another attribute (e.g. `mail`) therefore also works for the re-check. After restoring a backup a re-check runs immediately.
* **Without a service account** no re-check is possible (the collector does not know the user's password); the card says so and only the absolute session time applies. If domain login is switched off, sessions and tokens of domain users stop working.
* Local users and the emergency admin (`WEBUI_PASSWORD`) are never affected.
* Locked and expired accounts are also detected in OpenLDAP, 389 DS and FreeIPA. If an account name is reused, the new person does not inherit API tokens or sessions of the old one.
* **Check now** starts the check immediately and shows the state (last check, blocked users). Blocking, releasing, role changes, ended sessions and outage/return of the domain are written to the audit log (user *Domain*), an outage only once per fault. Login also rejects expired domain accounts.

## Emergency access and forgotten password

* `WEBUI_USER`/`WEBUI_PASSWORD` (Unraid template, Compose, `/etc/default/datacollector`) always work as admin. Leave them empty if not needed.
* A changed `WEBUI_PASSWORD` replaces the old one at the next start, a removed one invalidates it. A password set in the web UI itself stays; the old one also stays while there is no other admin (warning in the log).
* Docker: `docker exec datacollector python -m app.auth set-password <user> <new-password>`
* Raspberry Pi: `sudo -u datacollector env COLLECTOR_DB=/var/lib/datacollector/collector.db /opt/datacollector/venv/bin/python -m app.auth set-password <user> <new-password>` (in folder `/opt/datacollector`)
* Windows: `Datencollector.exe --set-password <user> <new-password>` (for the service, as administrator)
