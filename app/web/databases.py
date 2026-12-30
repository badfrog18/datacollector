"""Schreibziele (Datenbanken): Verwaltung, Test, Aufbewahrung/Verdichtung und Festplatten-Puffer."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field as PField

from .. import diag, internal_db, migrate, retention, secretutil, store, targets as targets_mod, usage
from ..targets import TARGET_TYPES, targets
from . import common, dbquery

router = APIRouter()


class TargetIn(BaseModel):
    name: str
    type: str
    enabled: bool = True
    params: dict[str, Any] = {}


def _mask_target(t):
    """Kopie des Ziels mit Platzhalter statt Passwörtern."""
    t = dict(t)
    cls = TARGET_TYPES.get(t["type"])
    t["params"] = secretutil.mask_params(t["params"], cls.fields if cls else [],
                                         secretutil.secret_keys(TARGET_TYPES.values(), "fields"))
    return t


# ---------- Schreibziele ----------
@router.get("/api/target-types")
def target_types():
    """Verfügbare Datenbank-Typen mit ihren Feldern."""
    return [c.describe() for c in TARGET_TYPES.values()]


@router.get("/api/targets")
def list_targets():
    """Alle Ziele, Geheimnisse maskiert."""
    return [_mask_target(t) for t in store.list_targets()]


def _check_target(t: TargetIn, tid: int | None = None):
    """Ziel vor dem Speichern prüfen: Typ, Pflichtfelder, eigene Prüfung des Typs, Aufbewahrung.
    Zwei interne Datenbanken dürfen nicht dieselbe Datei benutzen."""
    if t.type not in TARGET_TYPES:
        raise HTTPException(400, f"Unbekannter Zieltyp {t.type}")
    for f in TARGET_TYPES[t.type].fields:
        if f.required and not str(t.params.get(f.key, "")).strip():
            raise HTTPException(400, f"Feld '{f.label}' fehlt")
    check = getattr(TARGET_TYPES[t.type], "validate", None)
    if check:
        try:
            check(t.params)
        except ValueError as e:
            raise HTTPException(400, str(e))
    if t.type == internal_db.TYPE_ID and (other := internal_db.file_owner(t.params, tid)):
        raise HTTPException(400, f"Diese Datei verwendet schon die Datenbank „{other['name']}“ – bitte einen anderen "
                                 f"Dateinamen wählen")
    try:
        retention.cfg(t.params)
    except retention.RetentionError as e:
        raise HTTPException(400, str(e))


@router.post("/api/targets")
def create_target(t: TargetIn):
    """Ziel anlegen."""
    _check_target(t)
    data = t.model_dump()
    data["params"] = common.clean_params(data["params"])
    try:
        tid = store.create_target(data)
    except Exception as e:
        raise HTTPException(400, str(e))
    targets.reload()
    return {"id": tid}


@router.put("/api/targets/{tid}")
def update_target(tid: int, t: TargetIn):
    """Ziel ändern."""
    old = store.get_target(tid)
    if not old:
        raise HTTPException(404)
    _check_target(t, tid)
    data = t.model_dump()
    data["params"] = common.merge_secrets(common.clean_params(data["params"]), old["params"], t.type, old["type"])
    try:
        store.update_target(tid, data)
    except Exception as e:
        raise HTTPException(400, str(e))
    targets.reload()
    usage.refresh(tid)
    return {"ok": True}


@router.delete("/api/targets/{tid}")
def delete_target(tid: int):
    """Ziel aus der Konfiguration löschen."""
    store.delete_target(tid)
    retention.forget(tid)
    usage.forget(tid)
    targets.reload()
    return {"ok": True}


@router.post("/api/targets/test")
async def test_target(t: TargetIn, id: int | None = None):
    """Testet die übergebenen (evtl. ungespeicherten) Werte; maskierte Passwörter kommen aus dem gespeicherten Ziel."""
    if t.type not in TARGET_TYPES:
        return {"ok": False, "error": "Unbekannter Zieltyp"}
    params = common.clean_params(t.params)
    if id:
        old = store.get_target(id)
        if old:
            params = common.merge_secrets(params, old["params"], t.type, old["type"])
    tgt = TARGET_TYPES[t.type](params)
    try:
        return {"ok": True, **(await common.run_probe(tgt.test))}
    except Exception as e:
        return {"ok": False, "error": diag.redact(f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}")[:600]}
    finally:
        tgt.close()


# ---------- Aufbewahrung/Verdichtung ----------
def _target_or_404(tid):
    """Ziel laden oder mit 404 abbrechen."""
    t = store.get_target(tid)
    if not t:
        raise HTTPException(404)
    return t


@router.get("/api/targets/{tid}/retention")
def retention_info(tid: int):
    """Stand der Aufbewahrung."""
    return retention.info(_target_or_404(tid))


@router.post("/api/targets/{tid}/retention/preview")
async def retention_preview(tid: int):
    """Vorschau, was die Verdichtung ändern würde. Es wird nichts gelöscht."""
    t = _target_or_404(tid)
    try:
        return await dbquery.run_job(retention.preview, t)
    except HTTPException:   # zu viele gleichzeitige Abfragen
        raise
    except retention.RetentionError as e:
        raise HTTPException(400, str(e))
    except TimeoutError as e:
        raise HTTPException(504, str(e))
    except Exception as e:
        raise HTTPException(502, diag.redact(f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}")[:400])


# Der Fingerabdruck belegt, welche Einstellungen der Benutzer in der Vorschau gesehen hat.
class RetentionConfirm(BaseModel):
    fingerprint: str


@router.post("/api/targets/{tid}/retention/confirm")
def retention_confirm(tid: int, b: RetentionConfirm):
    """Aufbewahrung freigeben. Der Fingerabdruck stellt sicher, dass genau die gezeigten Einstellungen bestätigt werden."""
    try:
        retention.confirm(_target_or_404(tid), b.fingerprint)
    except retention.RetentionError as e:
        raise HTTPException(400, str(e))
    return retention.info(store.get_target(tid))


@router.post("/api/targets/{tid}/retention/run")
def retention_run(tid: int):
    """Verdichtung jetzt anstoßen, nur nach Bestätigung."""
    t = _target_or_404(tid)
    if not retention.confirmed(t):
        raise HTTPException(400, "Aufbewahrung ist nicht bestätigt")
    retention.wake(tid)
    return {"ok": True}


# ---------- Alte Werte übernehmen ----------
class MigrationIn(BaseModel):
    source: int = PField(ge=0, le=2**63 - 1)   # größere Zahlen kann SQLite nicht suchen
    target: int = PField(ge=0, le=2**63 - 1)
    since: float | None = PField(None, ge=0, le=4102444800)   # Unix-Sekunden, leer = alles
    full: bool = False


@router.get("/api/migration")
def migration_state():
    """Stand der laufenden bzw. letzten Übernahme."""
    return migrate.state()


@router.post("/api/migration/preview")
async def migration_preview(m: MigrationIn):
    """Zählt, was übernommen würde. Es wird nichts geschrieben."""
    try:
        return await common.run_probe(migrate.preview, m.source, m.target, m.since)
    except migrate.MigrationBusy as e:
        raise HTTPException(409, str(e))
    except (migrate.MigrationError, retention.RetentionError) as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, migrate._err(e, store.get_target(m.source)))


@router.post("/api/migration/start")
def migration_start(m: MigrationIn):
    """Übernahme starten bzw. fortsetzen."""
    try:
        return migrate.start(m.source, m.target, m.since, m.full)
    except (migrate.MigrationError, retention.RetentionError) as e:
        raise HTTPException(400, str(e))


@router.post("/api/migration/stop")
def migration_stop():
    """Übernahme anhalten."""
    return migrate.stop_job()


# ---------- Festplatten-Puffer ----------
class BufferSettings(BaseModel):
    max_mb: float = PField(3072, ge=10, le=1_000_000)
    warn_pct: float = PField(80, ge=1, le=100)


@router.get("/api/buffer")
def get_buffer():
    """Einstellungen, Ordner und freier Platz des Puffers."""
    return {**targets_mod.buffer_settings(), "dir": targets_mod.buffer_dir(), **targets_mod.buffer_space()}


@router.put("/api/buffer")
def put_buffer(b: BufferSettings):
    """Puffergröße ändern. Die Ziele werden neu geladen, damit die Grenze sofort gilt."""
    store.set_setting("buffer", b.model_dump())
    targets.reload()
    return {"ok": True}
