"""Verbindungen zu Geräten: anlegen, ändern, starten/stoppen, testen, durchsuchen, dazu der Live-Status."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field as PField

from .. import devtemplates, diag, secretutil, store
from ..collector import browse_connection, manager, test_connection
from ..plugins import REGISTRY
from ..targets import targets
from . import common, fastjson

router = APIRouter()


class ConnectionIn(BaseModel):
    name: str
    type: str
    enabled: bool = False
    interval_s: float = PField(5, ge=0.1)
    measurement: str = ""
    tags: dict[str, str] = {}
    params: dict[str, Any] = {}
    targets: list[int] = []
    write: dict[str, Any] = {}   # {"mode": "immer"|"aenderung", "deadband": 0.5, "heartbeat_s": 900}
    record_status: bool | None = None   # Verbindungsstatus (1/0) als eigene Variable aufzeichnen; None = unverändert
    folder: list[str] | None = None     # Ordner im Gerätebaum, bis zu 4 Ebenen; None = unverändert, [] = ohne Ordner


def _validate(c: ConnectionIn):
    """Typ, Schreibmodus und Pflichtfelder prüfen."""
    if c.type not in REGISTRY:
        raise HTTPException(400, f"Unbekannter Verbindungstyp {c.type}")
    try:
        common.check_write(c.write)
        store.folder_path(c.folder)
    except ValueError as e:
        raise HTTPException(400, str(e))
    for f in REGISTRY[c.type].connection_fields:
        if f.required and not str(c.params.get(f.key, "")).strip():
            raise HTTPException(400, f"Feld '{f.label}' fehlt")
        if f.type == "select" and isinstance(c.params.get(f.key), (list, dict)):   # sonst scheitert erst das Lesen
            raise HTTPException(400, f"Feld '{f.label}' ist ungültig")


@router.get("/api/plugins")
def plugins():
    """Verfügbare Verbindungstypen mit ihren Feldern. Daraus baut die Oberfläche die Formulare."""
    out = [cls.describe() for cls in REGISTRY.values()]
    own = [t["name"] for t in devtemplates.list_templates() if t["family"] == "modbus"]
    for p in out:   # eigene Modbus-Vorlagen in der Auswahl „Gerätevorlage“ anbieten
        p["templates"] = devtemplates.allowed_type(p["type_id"])
        for f in p["connection_fields"]:
            if f["key"] == "template" and devtemplates.family(p["type_id"]) == "modbus":
                f["options"] = f["options"] + [devtemplates.PREFIX + n for n in own]
    return out


_conns = fastjson.Shared(None)    # gilt bis zur nächsten Änderung der Konfiguration
_status = fastjson.Shared(1.0)    # die Oberfläche fragt alle 2 s, je offenem Browser


@router.get("/api/connections")
def connections(request: Request):
    """Alle Verbindungen mit Variablen, Geheimnisse maskiert."""
    return _conns.get(store.config_gen(), _connections).response(request)


def _connections() -> list[dict]:
    """Inhalt von /api/connections."""
    out = []
    for c in store.list_connections():
        c = common.mask_conn(c)
        c["variables"] = [{**v, "params": secretutil.mask_var(v["params"])} for v in store.list_variables(c["id"])]
        c["record_status"] = any(store.is_status(v) and v["enabled"] for v in c["variables"])
        out.append(c)
    return out


@router.post("/api/connections")
def create_conn(c: ConnectionIn, request: Request):
    """Verbindung anlegen und bei Bedarf gleich starten (auch vom MCP-Server benutzt)."""
    common.sql_guard(request, c.type)
    _validate(c)
    if secretutil.masked_header_names((c.params or {}).get(secretutil.HEADERS_KEY)):
        raise HTTPException(400, "Zusätzliche Header: Werte bitte neu eingeben")
    try:
        cid = store.create_connection(c.model_dump())
        if c.record_status:
            store.set_record_status(cid, True)
    except Exception as e:
        raise HTTPException(400, str(e))
    if c.enabled:
        manager.start(cid)
    return {"id": cid}


@router.put("/api/connections/{cid}")
def update_conn(cid: int, c: ConnectionIn, request: Request):
    """Verbindung ändern. start() ersetzt einen laufenden Lese-Thread (auch vom MCP-Server benutzt)."""
    old = common.conn_or_404(cid)
    common.sql_guard(request, old["type"])
    common.sql_guard(request, c.type)
    _validate(c)
    data = c.model_dump()
    if "write" not in c.model_fields_set:
        data.pop("write")
    if c.folder is None:
        data.pop("folder")
    data["params"] = common.merge_secrets(data["params"], old["params"], c.type, old["type"])
    common.check_var_secrets(cid, data["params"], old["params"], c.type != old["type"])
    # Nur einsortiert: Das Lesen läuft weiter, ohne neu zu verbinden.
    only_folder = (c.record_status in (None, store.records_status(cid))
                   and [k for k, v in data.items() if k in old and v != old[k]] == ["folder"])
    try:
        store.update_connection(cid, data)
        if c.record_status is not None:
            store.set_record_status(cid, c.record_status)
    except Exception as e:
        raise HTTPException(400, str(e))
    if not only_folder:
        manager.start(cid) if c.enabled else manager.stop(cid)
    return {"ok": True}


@router.delete("/api/connections/{cid}")
def delete_conn(cid: int, request: Request):
    """Verbindung anhalten und löschen. Die Messwerte in den Datenbanken bleiben."""
    c = store.get_connection(cid)
    if c:
        common.sql_guard(request, c["type"])
    manager.stop(cid)
    store.delete_connection(cid)
    return {"ok": True}


class ConnBulk(BaseModel):
    ids: list[int] = PField(max_length=10_000)
    action: str = "update"           # update | start | stop | delete
    set: dict[str, Any] = {}         # interval_s, targets, tags (+tags_merge), measurement, write_patch, record_status, folder


@router.post("/api/connections/bulk-update")
def bulk_update_conns(b: ConnBulk, request: Request):
    """Mehrere Verbindungen gemeinsam ändern, starten, stoppen oder löschen. Rechte werden vorab für alle geprüft."""
    known = {c["id"]: c for c in store.list_connections()}
    ids = [i for i in dict.fromkeys(b.ids) if i in known]   # jede Verbindung nur einmal
    if b.action != "update" or set(b.set) != {"folder"}:   # Einsortieren ändert an der Quelle nichts
        for cid in ids:
            common.sql_guard(request, known[cid]["type"])
    if b.action == "update":
        try:
            common.check_write((b.set or {}).get("write_patch"), patch=True)
            if (b.set or {}).get("interval_s") not in (None, ""):
                b.set["interval_s"] = store.finite_num(b.set["interval_s"], "Abfrageintervall", 0, 10 ** 7)
            if not isinstance((b.set or {}).get("record_status"), (bool, type(None))):
                raise ValueError("Verbindungsstatus aufzeichnen: true oder false erwartet")
            if "folder" in (b.set or {}):
                b.set["folder"] = store.folder_path(b.set["folder"])
        except ValueError as e:
            raise HTTPException(400, str(e))
    for cid in ids:
        c = known[cid]
        if b.action == "delete":
            manager.stop(cid)
            store.delete_connection(cid)
        elif b.action == "start":
            store.update_connection(cid, {"enabled": True})
            manager.start(cid)
        elif b.action == "stop":
            store.update_connection(cid, {"enabled": False})
            manager.stop(cid)
        else:
            s_, data = b.set, {}
            if s_.get("interval_s") not in (None, ""):
                data["interval_s"] = max(0.1, float(s_["interval_s"]))
            if "targets" in s_:
                data["targets"] = [int(x) for x in s_["targets"] or []]
            if "measurement" in s_:
                data["measurement"] = s_["measurement"] or ""
            if "tags" in s_:
                data["tags"] = {**(c.get("tags") or {}), **(s_["tags"] or {})} if s_.get("tags_merge") else (s_["tags"] or {})
            if s_.get("write_patch"):
                w = dict(c.get("write") or {})
                for k, x in s_["write_patch"].items():
                    if x is None:
                        w.pop(k, None)
                    else:
                        w[k] = x
                data["write"] = w
            status = s_.get("record_status")
            if status is not None:
                store.set_record_status(cid, status)
            if "folder" in s_:
                store.update_connection(cid, {"folder": s_["folder"]})   # ohne Neustart der Verbindung
            if data:
                store.update_connection(cid, data)
            if data or status is not None:
                manager.restart_if_running(cid)
    return {"changed": len(ids)}


class FolderMove(BaseModel):
    folder: list[str] = PField(max_length=10)   # bisheriger Ordner
    to: list[str] = PField(max_length=10)       # neuer Pfad; kürzer = Ordner auflösen


@router.post("/api/connections/move-folder")
def move_folder(m: FolderMove):
    """Ordner mit allen Unterordnern umbenennen oder verschieben. Die Verbindungen laufen dabei weiter."""
    try:
        n = store.move_folder(m.folder, m.to)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not n:
        raise HTTPException(404, "Ordner nicht gefunden")
    return {"changed": n}


@router.post("/api/connections/{cid}/start")
def start_conn(cid: int):
    """Starten und merken, damit die Verbindung auch nach einem Neustart läuft."""
    common.conn_or_404(cid)
    store.update_connection(cid, {"enabled": True})
    manager.start(cid)
    return {"ok": True}


@router.post("/api/connections/{cid}/stop")
def stop_conn(cid: int):
    """Stoppen und merken, damit die Verbindung auch nach einem Neustart aus bleibt."""
    common.conn_or_404(cid)
    store.update_connection(cid, {"enabled": False})
    manager.stop(cid)
    return {"ok": True}


def _plugin_of(c):
    """Plugin einer Verbindung; 409 statt 500, wenn der Typ nicht geladen ist (z. B. fehlende Bibliothek)."""
    p = REGISTRY.get(c["type"])
    if p is None:
        raise HTTPException(409, f"Verbindungstyp „{c['type']}“ ist nicht verfügbar (Plugin nicht geladen)")
    return p


@router.post("/api/connections/{cid}/reload-symbols")
def reload_symbols(cid: int):
    """Symboltabelle einer laufenden Verbindung neu laden (z. B. S7CommPlus nach einem Download in die SPS)."""
    c = common.conn_or_404(cid)
    if not _plugin_of(c).supports_reload:
        raise HTTPException(400, "Dieser Verbindungstyp hat keine Symboltabelle")
    if not manager.reload_symbols(cid):
        raise HTTPException(409, "Verbindung ist nicht verbunden (beim Verbinden wird die Symboltabelle ohnehin neu geladen)")
    return {"ok": True}


@router.post("/api/connections/{cid}/test")
async def test_conn(cid: int):
    """Verbindung testen. Ein Fehlschlag ist ein normales Ergebnis und kommt deshalb mit Status 200."""
    c = common.conn_or_404(cid)
    try:
        return await common.run_probe(test_connection, c, store.list_variables(cid))
    except Exception as e:
        return JSONResponse({"ok": False, "error": diag.redact(f"{type(e).__name__}: {e}")[:500]}, status_code=200)


@router.post("/api/connections/{cid}/browse")
async def browse_conn(cid: int, request: Request):
    """Variablen am Gerät suchen. Eigene Modbus-Vorlagen beantwortet der Collector selbst, ohne das Gerät zu fragen."""
    c = common.conn_or_404(cid)
    common.sql_guard(request, c["type"])   # zeigt alle Tabellen und Spalten der Datenbank
    if not _plugin_of(c).supports_browse:
        raise HTTPException(400, "Dieser Verbindungstyp kann nicht durchsuchen")
    tname = str(c["params"].get("template") or "")
    if devtemplates.family(c["type"]) == "modbus" and tname.startswith(devtemplates.PREFIX):
        t = devtemplates.by_name(tname[len(devtemplates.PREFIX):])
        if not t:
            return {"ok": False, "error": f"Eigene Vorlage {tname[len(devtemplates.PREFIX):]} gibt es nicht mehr"}
        return {"ok": True, "items": devtemplates.items_for(t, c)}
    try:
        return {"ok": True, "items": await common.run_probe(browse_connection, c)}
    except Exception as e:
        return {"ok": False, "error": diag.redact(f"{type(e).__name__}: {e}")[:500]}


@router.get("/api/status")
def status(request: Request):
    """Live-Status aller Verbindungen und Datenbanken (wird von der Oberfläche laufend abgefragt).

    Wird höchstens einmal je Sekunde erzeugt und an alle Nutzer verteilt, nach Start, Stopp oder Änderung sofort neu."""
    return _status.get((store.config_gen(), manager.gen), lambda: {
        "version": request.app.version, "targets": targets.status(), "connections": manager.status()}).response(request)
