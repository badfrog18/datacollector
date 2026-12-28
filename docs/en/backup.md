# Configuration backup

Tab **Backup** (admin only). The complete configuration (`collector.db`) is backed up: connections, variables, databases, users, API tokens, views, dashboards, reports, device templates, notifications and alarms. The measured values themselves are in the databases and are not included. Neither is the [log of errors and warnings](diagnostics.md#errors-and-warnings) (`log.db`). The audit log is included; a longer [retention](diagnostics.md#log-retention) makes backups larger.

## Automatic

* Every day at the configured **hour** (default 3 am) a consistent copy, also while running.
* The last **N** automatic backups are kept (default 14). Manual, uploaded and pre-restore backups stay until you delete them.
* If the automatic backup fails (e.g. disk full), [notifications](notifications.md) report it.

## Location

Default: `<data folder>/backups`. With the environment variable `BACKUP_DIR` another folder, e.g. a separate Unraid share:

* **Unraid:** in the template under *Show more settings* set **Backup folder** to e.g. `/mnt/user/backup/datacollector` (`BACKUP_DIR` stays `/backups`).
* **Docker:** `-v /path/backups:/backups -e BACKUP_DIR=/backups`.

The container creates the folder and hands it to `PUID`/`PGID`.

## Additional backup destination (SMB, S3, WebDAV)

At the bottom of the **Backup** tab (admins only): every backup is additionally copied to

| Type | Examples | Main fields |
|---|---|---|
| **SMB share** | Windows server, NAS | server, share, subfolder, user (`DOMAIN\user`), port 445, optionally *enforce SMB encryption (SMB 3)*. If the session requires signing or encryption, the server must respond accordingly |
| **S3 compatible** | AWS, MinIO, Backblaze B2, Wasabi | endpoint URL, region, bucket (must exist), folder in bucket, access/secret key |
| **WebDAV** | Nextcloud, ownCloud, NAS | folder URL (Nextcloud: `https://cloud.example.com/remote.php/dav/files/USER/Backups`), user, app password |

* **Synchronisation** instead of single copies: whatever is missing at the destination is caught up (also after start-up and outages). Uploaded backups are not transferred.
* The destination keeps the last **N** automatic backups (default 30); manual ones stay until you delete them there.
* **Encryption** (on by default): AES-256 zip before uploading (`*.db.zip`, opens with 7-Zip). Passphrase at least 12 characters, from the interface or the environment variable **`BACKUP_PASSPHRASE`** (takes precedence). It is never logged and never returned to the interface. **Keep it safe** – without the passphrase the backup cannot be restored.
* **Test destination** (create folder, write, list and delete a test file – with the values from the form) and **Transfer now**.
* Timeout 10 s to connect / 30 s per request; retries after 1, 5 and 15 min, then hourly. Errors show up in diagnostics and are reported via [notifications](notifications.md). Passwords, keys and the passphrase are removed from error messages; stored passwords stay masked and are not reused when the address changes.

Encrypted backups (`.db.zip`) can be restored via **Upload**; the passphrase is asked for (empty = the stored one).

## List

**Back up now**, **Download**, **Upload** (backup from another machine), **Restore** and **Delete**. Download and restore are recorded in the audit log.

## Restore

1. The current state is backed up first ("vor-wiederherstellung-…").
2. The file is checked: SQLite, not corrupted, Datencollector tables, no foreign triggers/views, not from a newer version.
3. All connections restart, all users have to log in again.
4. Audit log and meter states stay current.

!!! warning "Confidential"
    Backups contain the passwords and tokens of connections and databases and the users' password hashes, so nothing has to be re-entered after a restore. Active sessions are removed. Files are readable by the collector only (0600/0700) – protect the backup folder or share as well.

Difference to **Export/Import**: the export contains only connections, variables, views, dashboards, reports and alarm rules, without passwords – meant for transferring to another installation.

## Note: WAL mode

`collector.db` runs in WAL mode; while running, `collector.db-wal` and `collector.db-shm` sit next to it. **Do not copy the file by hand while the collector is running** (the copy may miss changes still in the `-wal` file): stop the collector first or use the built-in backup, which is always a single consistent file. A `collector.db` copied by hand anyway can still be uploaded and restored (WAL leftovers are removed). If WAL is not possible (e.g. network drive), the previous mode stays and a hint appears in the log.
