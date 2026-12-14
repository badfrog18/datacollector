# Users and login

Applies to all versions. The interface is **never reachable without login**; the first admin is created with the setup code ([Getting started](getting-started.md)).

| Role | may |
|---|---|
| **Admin** | everything: connections, variables, databases, notifications, backup, users, domain login |
| **Editor** | connections, variables, history, views, dashboards, downloading reports (no databases, notifications, backup, users, SQL sources) |
| **Viewer** | only shared views under `/ansicht` and shared dashboards, time range freely selectable; no API access |

* Tab **Users**: create, lock, reset password, change role. Everyone can change their own password (min. 8 characters). Passwords are stored only as a hash (PBKDF2).
* After 5 failed attempts the user name is locked for 5 minutes (20 failed attempts per IP). Sessions expire after 12 h without use (`SESSION_HOURS`).
* **Audit log:** logins, failed attempts and every change with user and time (last 5000 entries).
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

## Emergency access and forgotten password

* `WEBUI_USER`/`WEBUI_PASSWORD` (Unraid template, Compose, `/etc/default/datacollector`) always work as admin. Leave them empty if not needed.
* Docker: `docker exec datacollector python -m app.auth set-password <user> <new-password>`
* Raspberry Pi: `sudo -u datacollector env COLLECTOR_DB=/var/lib/datacollector/collector.db /opt/datacollector/venv/bin/python -m app.auth set-password <user> <new-password>` (in folder `/opt/datacollector`)
* Windows: `Datencollector.exe --set-password <user> <new-password>` (for the service, as administrator)
