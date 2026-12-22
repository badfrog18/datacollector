"""Gemeinsame Helfer der Endpunkte für Verbindungen, Variablen und Datenbanken.

Geheimnisse verlassen den Server nie im Klartext: mask_conn() ersetzt sie durch einen Platzhalter, und
merge_secrets() setzt beim Speichern wieder den gespeicherten Wert ein.
"""
from __future__ import annotations

import math

from fastapi import HTTPException, Request

from .. import condition as condition_mod, secretutil, store
from ..plugins import REGISTRY
from . import guard


SECRET = secretutil.SECRET


def mask_conn(conn):
    """Kopie der Verbindung mit Platzhalter statt Passwörtern und Header-Werten."""
    conn = dict(conn)
    cls = REGISTRY.get(conn["type"])
    if cls:
        p = dict(conn["params"])
        for f in cls.connection_fields:
            if f.type == "password" and p.get(f.key):
                p[f.key] = SECRET
            elif f.key == secretutil.HEADERS_KEY and p.get(f.key):
                p[f.key] = secretutil.mask_headers(p[f.key])
        conn["params"] = p
    return conn


def merge_secrets(new_params, old_params):
    """Platzhalter in den neuen Parametern durch die gespeicherten Geheimnisse ersetzen (400, wenn das nicht zulässig ist)."""
    try:
        return secretutil.merge(new_params, old_params)
    except secretutil.SecretReuseError as e:
        raise HTTPException(400, str(e))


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
