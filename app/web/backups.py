"""Export/Import der Konfiguration und Sicherungen (lokal und auf ein zusätzliches Ziel).

Unterschied: Der Export enthält keine Passwörter und ist zum Weitergeben gedacht, eine Sicherung enthält alles.
"""
from __future__ import annotations

import logging
import sys

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field as PField

from .. import adcheck, auth, backup, meter as meter_mod, remote_backup, secretutil, store
from ..collector import manager
from ..plugins import REGISTRY
from ..targets import targets
from . import common, guard

log = logging.getLogger("datacollector")

router = APIRouter()

MAX_FLOAT = sys.float_info.max


def _strip_conn_secrets(c):
    """Geheimnisse aus einer Verbindung entfernen. Auch ohne geladenes Plugin fallen die üblichen Schlüssel weg."""
    cls = REGISTRY.get(c["type"])
    secret = {f.key for f in (cls.connection_fields if cls else []) if f.type == "password"} | {"password", "token", "headers"}
    c["params"] = {k: secretutil.mask_text(v, "") for k, v in c["params"].items() if k not in secret}
    for v in c.get("variables") or []:
        v["params"] = {k: secretutil.mask_text(x, "") for k, x in (v.get("params") or {}).items()}
    return c


@router.get("/api/export")
def export():
    """Konfiguration ohne Passwörter, Tokens und HTTP-Header (die nach dem Import neu eingeben)."""
    data = store.export_all()
    data["connections"] = [_strip_conn_secrets(c) for c in data.get("connections", [])]
    for t in data.get("targets", []):
        t["params"] = {k: secretutil.mask_text(v, "") for k, v in t["params"].items()}
    data["note"] = "Ohne Passwörter/Tokens – nach dem Import in den Verbindungen, Datenbanken und Kanälen neu eintragen."
    return JSONResponse(data, headers={"Content-Disposition": "attachment; filename=datacollector-config.json"})


def _check_import(data: dict) -> None:
    """Export vor dem Einspielen prüfen und Zahlen umwandeln. Muss vor import_all laufen: Mit replace sind die
    vorhandenen Verbindungen sonst schon gelöscht, wenn ein Fehler auffällt."""
    def num(d, key, label, lo, hi):
        if d.get(key) in (None, ""):
            d.pop(key, None)                     # fehlt = Vorgabe der Datenbank
        else:
            d[key] = store.finite_num(d[key], label, lo, hi)

    def items(d, key):
        lst = d.get(key) or []
        if not isinstance(lst, list) or not all(isinstance(x, dict) and isinstance(x.get("name"), str) for x in lst):
            raise ValueError(f"„{key}“: Liste mit Namen erwartet")
        d[key] = lst
        return lst

    items(data, "targets")
    for c in items(data, "connections"):
        try:
            num(c, "interval_s", "Abfrageintervall", 0, 10 ** 7)
            if "interval_s" in c:
                c["interval_s"] = max(0.1, c["interval_s"])
            common.check_write(c.get("write"))
            c["folder"] = store.folder_path(c.get("folder"))
            for v in items(c, "variables"):
                num(v, "scale", "Faktor", -MAX_FLOAT, MAX_FLOAT)
                num(v, "offset", "Offset", -MAX_FLOAT, MAX_FLOAT)
                num(v, "interval_s", "Abfrageintervall", 0, 10 ** 7)
                common.check_write(v.get("write"))
                m = v.get("meter") or {}
                if not isinstance(m, dict):
                    raise ValueError("Zähler: Objekt erwartet")
                num(m, "rollover", "Zähler-Überlauf", 0, 1e18)
                num(m, "max_per_h", "Zähler: max. Verbrauch je Stunde", 0, 1e12)
        except ValueError as e:
            raise ValueError(f"{c['name']}: {e}") from None


@router.post("/api/import")
def import_cfg(data: dict, replace: bool = False):
    """Export einspielen. Alle Verbindungen stehen dabei still, damit niemand mit halb ersetzter Konfiguration liest."""
    try:
        _check_import(data)
    except ValueError as e:
        raise HTTPException(400, f"Import abgelehnt, nichts geändert – {e}")
    manager.stop_all()
    store.import_all(data, replace=replace)
    targets.reload()
    manager.start_all()
    return {"ok": True}


# ---------- Sicherungen der Konfiguration (nur Admin) ----------
class BackupSettings(BaseModel):
    enabled: bool = True
    hour: int = PField(3, ge=0, le=23)
    keep: int = PField(14, ge=1, le=365)


def _backup_err(e):
    """Fehler in eine HTTP-Antwort übersetzen. Unerwartete Fehler stehen nur im Protokoll, sie könnten Pfade verraten."""
    if isinstance(e, FileNotFoundError):
        raise HTTPException(404, "Sicherung nicht gefunden")
    if isinstance(e, backup.BackupError):
        raise HTTPException(400, str(e))
    log.error("Sicherung: %s", e)
    raise HTTPException(500, "Sicherung fehlgeschlagen – Details im Protokoll")


@router.get("/api/backups")
def backups_list():
    """Vorhandene Sicherungen und Einstellungen."""
    return {**backup.state(), "items": backup.list_backups()}


@router.post("/api/backups")
def backups_create():
    """Sofort eine Sicherung erstellen."""
    try:
        return backup.create("manuell")
    except Exception as e:
        _backup_err(e)


@router.put("/api/backups/settings")
def backups_settings(b: BackupSettings):
    """Uhrzeit und Anzahl der automatischen Sicherungen."""
    backup.save_cfg(b.enabled, b.hour, b.keep)
    return backup.state()


@router.post("/api/backups/upload")
async def backups_upload(request: Request):
    """Sicherungsdatei hochladen (Rohdaten im Body)."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > backup.MAX_UPLOAD:
            raise HTTPException(413, "Datei zu groß")
    data = bytes(data)
    try:
        if data[:4] == b"PK\x03\x04":      # verschlüsselte Sicherung vom zusätzlichen Ziel (.db.zip)
            pw = request.headers.get("X-Backup-Passphrase") or remote_backup.passphrase()
            data = await run_in_threadpool(remote_backup.decrypt, data, pw, backup.MAX_UPLOAD)
        return await run_in_threadpool(backup.save_upload, data)
    except remote_backup.RemoteError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        _backup_err(e)


# ---------- Zusätzliches Sicherungsziel (SMB, S3, WebDAV) ----------
class RemoteBackupIn(BaseModel):
    enabled: bool = False
    type: str
    params: dict = {}
    keep: int = PField(30, ge=1, le=365)
    encrypt: bool = True
    passphrase: str = PField("", max_length=500)


@router.get("/api/backups/remote")
def backups_remote_get():
    """Einstellungen und Stand des zusätzlichen Ziels."""
    return {"types": {k: {"label": v["label"], "fields": [f.to_dict() for f in v["fields"]]}
                      for k, v in remote_backup.TYPES.items()},
            "cfg": remote_backup.masked_cfg(), "state": remote_backup.state(), "min_passphrase": remote_backup.MIN_PASS}


@router.put("/api/backups/remote")
def backups_remote_save(b: RemoteBackupIn):
    """Zusätzliches Ziel speichern."""
    try:
        return remote_backup.save(b.model_dump())
    except (remote_backup.RemoteError, secretutil.SecretReuseError) as e:
        raise HTTPException(400, str(e))


@router.post("/api/backups/remote/test")
async def backups_remote_test(b: RemoteBackupIn):
    """Zusätzliches Ziel mit den Werten aus dem Formular testen."""
    try:
        return await common.run_probe(remote_backup.test, b.model_dump())
    except (remote_backup.RemoteError, secretutil.SecretReuseError) as e:
        raise HTTPException(400, str(e))


@router.post("/api/backups/remote/sync")
def backups_remote_sync():
    """Sicherungen jetzt zum zusätzlichen Ziel übertragen."""
    try:
        return remote_backup.sync()
    except remote_backup.RemoteError as e:
        raise HTTPException(400, str(e))


@router.get("/api/backups/{name}")
def backups_download(name: str, request: Request):
    """Sicherung herunterladen."""
    try:
        p = backup.path_for_download(name)
    except Exception as e:
        _backup_err(e)
    auth.audit(guard.user_of(request)["username"], "Sicherung heruntergeladen", name)
    return FileResponse(p, media_type="application/vnd.sqlite3", filename=name)


@router.delete("/api/backups/{name}")
def backups_delete(name: str):
    """Sicherung löschen."""
    try:
        backup.delete(name)
    except Exception as e:
        _backup_err(e)
    return {"ok": True}


def _before_restore():
    """Vor dem Wiederherstellen alles anhalten, damit nichts in die alte Konfiguration schreibt."""
    manager.stop_all()          # schreibt auch die Zählerstände weg


def _after_restore():
    """Nach dem Wiederherstellen Zwischenspeicher leeren und mit der neuen Konfiguration anlaufen."""
    meter_mod.clear_cache()
    manager._last_written.clear()
    targets.reload()
    manager.start_all()
    adcheck.kick()              # Benutzer/Sperren stammen aus der Sicherung: Domänenbenutzer sofort neu prüfen


@router.post("/api/backups/{name}/restore")
def backups_restore(name: str):
    """Konfiguration aus einer Sicherung wiederherstellen."""
    try:
        return backup.restore(name, before=_before_restore, after=_after_restore)
    except Exception as e:
        _backup_err(e)
