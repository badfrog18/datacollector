"""Schnelle JSON-Antworten für große Datenmengen (Live-Status, Verbindungsliste, Verlauf).

FastAPI wandelt Rückgabewerte Feld für Feld um, und zwar im Event-Loop. Bei 5000 Variablen stand der Webserver
dabei für alle Nutzer still. Hier wird direkt und im Threadpool kodiert, auf Wunsch einmal für alle Nutzer
(Shared), und mit gzip übertragen.
"""
from __future__ import annotations

import gzip
import json
import math
import re
import threading
import time

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response

GZIP_MIN = 1000   # darunter lohnt sich das Komprimieren nicht
_GZIP = re.compile(r"\bgzip\b(?!\s*;\s*q=0(\.0*)?\s*(,|$))", re.I)


def _finite(x):
    """NaN/±unendlich durch null ersetzen, JSON kennt sie nicht."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_finite(v) for v in x]
    return x


def encode(data) -> bytes:
    """Daten als JSON-Text."""
    kw = {"ensure_ascii": False, "separators": (",", ":"), "allow_nan": False, "default": jsonable_encoder}
    try:
        text = json.dumps(data, **kw)
    except ValueError:
        text = json.dumps(_finite(data), **kw)
    return text.encode("utf-8", "replace")   # einzelne Surrogate aus Gerätetexten dürfen die Antwort nicht verhindern


class Body:
    """Fertig kodierte Antwort, die an beliebig viele Nutzer gehen kann."""

    def __init__(self, data):
        self.raw = encode(data)
        # Stufe 1: bei JSON fast so klein wie die Voreinstellung, aber um ein Vielfaches schneller
        self.gz = gzip.compress(self.raw, 1) if len(self.raw) >= GZIP_MIN else None

    def response(self, request: Request) -> Response:
        """Antwort passend zum Browser, komprimiert nur, wenn er es kann."""
        headers = {"Vary": "Accept-Encoding"}
        if self.gz is not None and _GZIP.search(request.headers.get("accept-encoding", "")):
            return Response(self.gz, media_type="application/json", headers={**headers, "Content-Encoding": "gzip"})
        return Response(self.raw, media_type="application/json", headers=headers)


def respond(request: Request, data) -> Response:
    """Daten einmalig kodieren. Aus async-Endpunkten über run_in_threadpool aufrufen."""
    return Body(data).response(request)


class Shared:
    """Zuletzt erzeugte Antwort für alle Nutzer. Nur für Inhalte, die nicht vom Benutzer abhängen.

    Neu erzeugt wird sie, wenn sich key ändert oder sie älter als ttl Sekunden ist (None = kein Ablauf).
    Kommen mehrere Anfragen gleichzeitig, rechnet nur eine, die anderen warten auf das Ergebnis."""

    def __init__(self, ttl: float | None):
        self.ttl = ttl
        self._lock = threading.Lock()
        self._hit: tuple | None = None   # (key, erzeugt, Body)

    def get(self, key, make) -> Body:
        with self._lock:
            h = self._hit
            if h is None or h[0] != key or (self.ttl is not None and time.monotonic() - h[1] >= self.ttl):
                h = self._hit = (key, time.monotonic(), Body(make()))
            return h[2]
