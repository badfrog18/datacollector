"""Log der Fehler und Warnungen und Änderungsprotokoll als XML- oder Textdatei.

Hier liegt nur das gemeinsame Dateiformat. Welche Felder hineinkommen, bestimmen to_xml()/to_txt() in eventlog.py
und export_audit() in auth.py.
"""
from __future__ import annotations

import io
import re
import time
from datetime import datetime, timezone
from xml.sax.saxutils import escape, quoteattr

from fastapi import Response

from . import i18n

FORMAT_RX = "^(xml|txt)$"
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


def xml(root: str, version: str, clock: Clock, count: int, entries) -> bytes:
    """entries: Generator mit (id, [(Element, Wert), …]). Felder mit None fehlen in der Datei."""
    # Fortlaufend als Text statt als ElementTree-Baum, der bei 300.000 Einträgen ein Vielfaches an Speicher bräuchte
    out = io.BytesIO()

    def line(s):
        out.write(s.encode("utf-8") + b"\n")
    line('<?xml version="1.0" encoding="utf-8"?>')
    line(f'<{root} program="Datencollector" version={quoteattr(version)} created="{clock.iso(time.time())}" count="{count}">')
    for eid, fields in entries:
        line(f'  <entry id="{eid}">')
        for tag, val in fields:
            if val is not None:
                line(f'    <{tag}>{escape(_RX_CTRL.sub("?", str(val)))}</{tag}>')
        line("  </entry>")
    line(f"</{root}>")
    return out.getvalue()


def txt(title: str, version: str, clock: Clock, lang: str, head: tuple, rows: list[list], right: tuple = ()) -> bytes:
    """Tabelle mit ausgerichteten Spalten, eine Zeile je Eintrag; die letzte Spalte ist beliebig lang. right: Nummern
    der rechtsbündigen Spalten. BOM und CRLF für den Windows-Editor."""
    table = [[_RX_CTRL.sub("?", " ".join(str(c).split())) for c in r] for r in [[i18n.tr(h, lang) for h in head], *rows]]
    n = len(head) - 1
    width = [max(len(r[i]) for r in table) for i in range(n)]
    lines = [f"Datencollector {version} – {i18n.tr(title, lang)} – {clock.text(time.time())}", ""]
    for r in table:
        cells = [r[i].rjust(width[i]) if i in right else r[i].ljust(width[i]) for i in range(n)]
        lines.append("  ".join([*cells, r[n]]).rstrip())
    return ("\ufeff" + "\r\n".join(lines) + "\r\n").encode("utf-8", "replace")


def response(content: bytes, name: str, fmt: str) -> Response:
    """Datei zum Herunterladen mit Zeitstempel im Namen."""
    return Response(content, media_type="application/xml" if fmt == "xml" else "text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}-{time.strftime("%Y%m%d-%H%M%S")}.{fmt}"'})
