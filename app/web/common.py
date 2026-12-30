"""Gemeinsame Helfer der Endpunkte für Verbindungen, Variablen und Datenbanken.

Geheimnisse verlassen den Server nie im Klartext: mask_conn() ersetzt sie durch einen Platzhalter, und
merge_secrets() setzt beim Speichern wieder den gespeicherten Wert ein.
"""
from __future__ import annotations

import math

import anyio
from fastapi import HTTPException, Request

from .. import condition as condition_mod, secretutil, store
from ..plugins import REGISTRY
from . import guard


SECRET = secretutil.SECRET

# Verbindungstests, Suchen usw. warten auf fremde Geräte und Server. Sie bekommen eigene Threads: Im gemeinsamen
# Threadpool (40) legten viele hängende Aufrufe Anmeldung, Oberfläche und /health lahm.
PROBE_MAX = 8           # gleichzeitig insgesamt
PROBE_QUEUE = 16        # so viele weitere dürfen warten, danach 429
_probe: dict = {"limiter": None, "loop": None, "n": 0}


async def run_probe(fn, *args):
    """fn(*args) in einem der Threads für Tests und Suchen ausführen (429, wenn schon zu viele warten)."""
    import asyncio
    loop = asyncio.get_running_loop()
    if _probe["loop"] is not loop:   # der Limiter gehört zu einer Ereignisschleife (Tests starten mehrere)
        _probe.update(loop=loop, limiter=anyio.CapacityLimiter(PROBE_MAX), n=0)
    if _probe["n"] >= PROBE_MAX + PROBE_QUEUE:
        raise HTTPException(429, "Zu viele gleichzeitige Tests und Suchen – bitte gleich noch einmal",
                            headers={"Retry-After": "10"})
    _probe["n"] += 1
    try:
        return await anyio.to_thread.run_sync(fn, *args, limiter=_probe["limiter"])
    finally:
        if _probe["loop"] is loop:
            _probe["n"] -= 1


def mask_conn(conn):
    """Kopie der Verbindung mit Platzhalter statt Passwörtern und Header-Werten."""
    conn = dict(conn)
    cls = REGISTRY.get(conn["type"])
    conn["params"] = secretutil.mask_params(conn["params"], cls.connection_fields if cls else [],
                                            secretutil.secret_keys(REGISTRY.values(), "connection_fields"))
    return conn


def merge_secrets(new_params, old_params, new_type: str, old_type: str):
    """Platzhalter in den neuen Parametern durch die gespeicherten Geheimnisse ersetzen (400, wenn das nicht zulässig ist)."""
    try:
        secretutil.check_type(new_type, old_type, new_params)
        return secretutil.merge(new_params, old_params)
    except secretutil.SecretReuseError as e:
        raise HTTPException(400, str(e))


def check_var_secrets(cid: int, new: dict, old: dict, type_changed: bool = False):
    """Stehen Zugangsdaten in einer Variable (z. B. „?token=“ im Pfad), gehen sie mit einer neuen Adresse der Verbindung an
    einen anderen Server. Dann erst die Variable ändern, wie bei den Passwörtern der Verbindung."""
    if not type_changed and not secretutil.address_changed(new, old):
        return
    for v in store.list_variables(cid):
        if secretutil.mask_var(v["params"]) != v["params"]:
            raise HTTPException(400, f"Adresse geändert: Variable „{v['name']}“ enthält Zugangsdaten. Bitte dort zuerst entfernen "
                                     "und nach dem Ändern der Verbindung neu eingeben")


def _is_sql_source(conn_type: str) -> bool:
    """Ist der Verbindungstyp eine SQL-Quelle?"""
    from ..plugins._sql import SqlPlugin
    cls = REGISTRY.get(conn_type)
    return bool(cls and issubclass(cls, SqlPlugin))


def sql_guard(request: Request, conn_type: str):
    """SQL-Abfragen als Quelle (beliebiges SQL mit den Rechten des DB-Benutzers) nur für Admins."""
    if _is_sql_source(conn_type) and guard.user_of(request)["role"] != "admin":
        raise HTTPException(403, "SQL-Abfragen als Quelle darf nur ein Admin anlegen oder ändern")


def check_write(write: dict | None, patch: bool = False):
    """Schreibmodus prüfen: mode immer/aenderung, Totzone und Pflicht-Schreibabstand als endliche Zahl,
    Bedingung mit gültiger Formel-Syntax. Sonst landeten beliebige Texte in der Datenbank und in der
    Oberfläche. Leer/None heißt „nicht gesetzt“ (bei patch=True: Schlüssel entfernen)."""
    if write is None:
        return
    if not isinstance(write, dict):
        raise ValueError("Schreibmodus: Objekt erwartet")
    if write.get("mode") not in (None, "", "immer", "aenderung"):
        raise ValueError("Schreibmodus: „immer“ oder „aenderung“ erwartet")
    for k, label, hi in (("deadband", "Totzone", math.inf), ("heartbeat_s", "Spätestens schreiben nach (s)", 10 ** 7)):
        x = write.get(k)
        if x in (None, ""):
            continue
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not 0 <= x <= hi:
            raise ValueError(f"{label}: Zahl ab 0 erwartet" + (f" (höchstens {hi})" if hi != math.inf else ""))
    cond = write.get("condition")
    if cond in (None, ""):
        return
    if not isinstance(cond, str):
        raise ValueError("Bedingung muss Text sein")
    try:
        condition_mod.validate(cond)
    except ValueError as e:
        raise ValueError(f"Bedingung: {e}") from None


def conn_or_404(cid):
    """Verbindung laden oder mit 404 abbrechen."""
    c = store.get_connection(cid)
    if not c:
        raise HTTPException(404, "Verbindung nicht gefunden")
    return c


def clean_params(params):
    """Leerzeichen am Rand entfernen (Kopieren/Einfügen), außer beim Passwort, dort können sie gewollt sein."""
    return {k: (v.strip() if isinstance(v, str) and k not in ("password",) else v) for k, v in params.items()}
