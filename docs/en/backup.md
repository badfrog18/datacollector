# Configuration backup

Tab **Backup** (admin only). The complete configuration (`collector.db`) is backed up: connections, variables, databases, users, views, notifications and alarms. The measured values themselves are in the databases and are not included.

## Automatic

* Every day at the configured **hour** (default 3 am) a consistent copy, also while running.
* The last **N** automatic backups are kept (default 14). Manual, uploaded and pre-restore backups stay until you delete them.
* If the automatic backup fails (e.g. disk full), [notifications](notifications.md) report it.

## Location

Default: `<data folder>/backups`. With the environment variable `BACKUP_DIR` another folder, e.g. a separate Unraid share:

* **Unraid:** in the template under *Show more settings* set **Backup folder** to e.g. `/mnt/user/backup/datacollector` (`BACKUP_DIR` stays `/backups`).
* **Docker:** `-v /path/backups:/backups -e BACKUP_DIR=/backups`.

The container creates the folder and hands it to `PUID`/`PGID`.

## List

**Back up now**, **Download**, **Upload** (backup from another machine), **Restore** and **Delete**. Download and restore are recorded in the audit log.

## Restore

1. The current state is backed up first ("vor-wiederherstellung-…").
2. The file is checked: SQLite, not corrupted, Datencollector tables, no foreign triggers/views, not from a newer version.
3. All connections restart, all users have to log in again.
4. Audit log and meter states stay current.

!!! warning "Confidential"
    Backups contain the passwords and tokens of connections and databases and the users' password hashes, so nothing has to be re-entered after a restore. Active sessions are removed. Files are readable by the collector only (0600/0700) – protect the backup folder or share as well.

Difference to **Export/Import**: the export contains only connections, variables, views and alarm rules, without passwords – meant for transferring to another installation.
