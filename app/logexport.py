"""Log der Fehler und Warnungen und Änderungsprotokoll als XML- oder Textdatei.

Hier liegt nur das gemeinsame Dateiformat. Welche Felder hineinkommen, bestimmen export() in eventlog.py und
export_audit() in auth.py. Beide lesen seitenweise, damit weder der Speicher noch die Sperre der Datenbank darunter leidet.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from xml.sax.saxutils import escape, quoteattr

from fastapi.responses import StreamingResponse

from . import i18n

FORMAT_RX = "^(xml|txt)$"
PAGE = 500          # Einträge je Lesevorgang
TIME_WIDTH = 19     # Breite von Clock.text()
_RX_CTRL = re.compile(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")   # in XML 1.0 verboten


class Clock:
    """Zeiten in der Zeitzone des Browsers; der Container läuft oft in UTC. Unbekannter Name oder keine
    Zeitzonendaten (Windows): Ortszeit des Servers."""

    def __init__(self, tz: str = ""):
        try:
            from zoneinfo import ZoneInfo
            self.zone = ZoneInfo(tz) if tz else None
        except Exception:  # noqa: BLE001
            self.zone = None

    def _local(self, ts: float) -> datetime:
        return datetime.fromtimestamp(ts, timezone.utc).astimezone(self.zone)

    def iso(self, ts: float) -> str:
        """Für XML: ISO 8601 mit Zeitzone."""
        return self._local(ts).isoformat(timespec="seconds")

    def text(self, ts: float) -> str:
        """Für TXT: sortierbar und ohne Zeitzone."""
        return self._local(ts).strftime("%Y-%m-%d %H:%M:%S")


def _chunks(lines, size: int = 65536):
    """Zeilen zu größeren Blöcken zusammenfassen."""
    out, n = [], 0
    for s in lines:
        b = s.encode("utf-8", "replace")
        out.append(b)
        n += len(b)
        if n >= size:
            yield b"".join(out)
            out, n = [], 0
    if out:
        yield b"".join(out)


def xml(root: str, version: str, clock: Clock, count: int, entries):
    """Datei als Blöcke. entries: Generator mit (id, [(Element, Wert), …]). Felder mit None fehlen in der Datei."""
    def lines():
        yield '<?xml version="1.0" encoding="utf-8"?>\n'
        yield f'<{root} program="Datencollector" version={quoteattr(version)} created="{clock.iso(time.time())}" count="{count}">\n'
        for eid, fields in entries:
            yield f'  <entry id="{eid}">\n' + "".join(
                f'    <{tag}>{escape(_RX_CTRL.sub("?", str(val)))}</{tag}>\n' for tag, val in fields if val is not None) + "  </entry>\n"
        yield f"</{root}>\n"
    return _chunks(lines())


def txt(title: str, version: str, clock: Clock, lang: str, head: tuple, width: list[int], rows, right: tuple = ()):
    """Datei als Blöcke: Tabelle mit ausgerichteten Spalten, eine Zeile je Eintrag; die letzte Spalte ist beliebig lang.
    width: Breite der übrigen Spalten, vorab bestimmt, weil die Zeilen erst nach und nach kommen. right: Nummern der
    rechtsbündigen Spalten. BOM und CRLF für den Windows-Editor."""
    head = [i18n.tr(h, lang) for h in head]
    n = len(head) - 1
    width = [max(w, len(h)) for w, h in zip(width, head)]

    def line(r):
        r = [_RX_CTRL.sub("?", " ".join(str(c).split())) for c in r]
        cells = [r[i].rjust(width[i]) if i in right else r[i].ljust(width[i]) for i in range(n)]
        return "  ".join([*cells, r[n]]).rstrip() + "\r\n"

    def lines():
        yield f"\ufeffDatencollector {version} – {i18n.tr(title, lang)} – {clock.text(time.time())}\r\n\r\n"
        yield line(head)
        for r in rows:
            yield line(r)
    return _chunks(lines())


def response(content, name: str, fmt: str) -> StreamingResponse:
    """Datei zum Herunterladen mit Zeitstempel im Namen. content wird blockweise gesendet und nie ganz im Speicher
    gehalten: Bei 300.000 Einträgen wären das über 1 GB."""
    return StreamingResponse(content, media_type="application/xml" if fmt == "xml" else "text/plain; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{name}-{time.strftime("%Y%m%d-%H%M%S")}.{fmt}"'})
