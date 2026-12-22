"""Festplatten-Puffer für ein Schreibziel (SQLite-Datei im Datenordner).

Hält Datensätze, die gerade nicht geschrieben werden können, auch über Neustarts.
Die Größe ist auf max_mb begrenzt; ist sie erreicht, werden die ältesten Datensätze verworfen.
Zusätzlich bleibt auf dem Datenträger eine Reserve frei (reserve_bytes): dort liegt auch die Konfiguration.

Ausgelegt auch für Puffer mit vielen GB: Nichts hier liest oder zählt alle Datensätze. Die Ids sind lückenlos
(AUTOINCREMENT, entfernt wird nur vom Anfang), daher ist die Anzahl = größte Id - kleinste Id + 1.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import threading
import time

log = logging.getLogger("datacollector.diskqueue")

MB = 1024 * 1024
RESERVE_MB = 1024          # so viel bleibt auf dem Datenträger frei …
RESERVE_SHARE = 0.05       # … höchstens aber dieser Anteil (kleine Datenträger)
SHRINK_MIN = 32 * MB       # leere Datei erst ab dieser Größe verkleinern
SHRINK_RETRY_S = 600       # nach einem Fehlschlag so lange warten
TRIM_CHUNK = 50_000        # älteste Datensätze in Teilen verwerfen: kurze Transaktionen, kleine WAL-Datei
TRIM_SLACK = 64 * MB       # dabei etwas mehr Platz schaffen, damit nicht jedes put() löschen muss
TRIM_MAX_S = 2.0           # längstens so lange je put(), der Rest folgt beim nächsten
ROW_OVERHEAD = 16          # Byte je Datensatz zusätzlich zum JSON (Id, Längen, Seitenverwaltung)


class BufferFull(OSError):
    """Der Datenträger hat zu wenig freien Platz für weitere Datensätze."""


def disk_space(path: str) -> tuple[int, int] | None:
    """(frei, Reserve) in Byte für den Datenträger von path; None, wenn nicht zu ermitteln."""
    try:
        du = shutil.disk_usage(path)
    except OSError:
        return None
    return du.free, int(min(RESERVE_MB * MB, du.total * RESERVE_SHARE))


class DiskQueue:
    """Warteschlange auf der Festplatte: hinten anhängen, vorn lesen und erst nach dem Schreiben in die
    Datenbank löschen."""

    def __init__(self, path: str, max_mb: float):
        self.dir = os.path.dirname(path) or "."
        os.makedirs(self.dir, exist_ok=True)
        self.path = path
        self.max_bytes = max(10, float(max_mb)) * MB
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute(f"PRAGMA journal_size_limit={64 * MB}")
        self.db.execute("CREATE TABLE IF NOT EXISTS q (id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL)")
        self.db.commit()
        # Zwischenstand für Anzeige und Worker, damit diese nie auf die Sperre warten
        self._count = 0
        self._used = self._file = 0
        self._space = None
        self._shrink_after = 0.0
        self._done = 0   # bis zu dieser Id erledigt, auch wenn das Löschen aus der Datei noch aussteht
        self._measure()

    def __len__(self):
        return self._count

    def used_bytes(self) -> int:
        """Mit Daten belegter Platz (ohne freie Seiten in der Datei)."""
        return self._used

    def file_bytes(self) -> int:
        """Größe der Datei auf dem Datenträger."""
        return self._file

    def limit_bytes(self) -> float:
        """Wie viel der Puffer gerade belegen darf: eingestellte Größe, höchstens aber die vorhandene Datei
        plus der freie Platz ohne Reserve. Nie weniger als die Datei: Verwerfen gäbe dort keinen Platz frei."""
        if self._space is None:
            return self.max_bytes
        free, reserve = self._space
        return min(self.max_bytes, self._file + max(0, free - reserve))

    def disk_limited(self) -> bool:
        """True, wenn der freie Platz den Puffer enger begrenzt als die eingestellte Größe."""
        return self.limit_bytes() < self.max_bytes

    def _measure(self):
        """Anzahl, Belegung und freien Platz neu bestimmen (wenige Seitenzugriffe, unabhängig von der Größe)."""
        # zwei Unterabfragen: MIN und MAX in einem SELECT läse die ganze Tabelle
        lo, hi = self.db.execute("SELECT (SELECT MIN(id) FROM q), (SELECT MAX(id) FROM q)").fetchone()
        if lo is not None:
            lo = max(lo, self._done + 1)
        self._count = 0 if lo is None else max(0, hi - lo + 1)
        pc = self.db.execute("PRAGMA page_count").fetchone()[0]
        free = self.db.execute("PRAGMA freelist_count").fetchone()[0]
        ps = self.db.execute("PRAGMA page_size").fetchone()[0]
        self._page = ps
        self._file = pc * ps
        self._used = (pc - free) * ps
        self._space = disk_space(self.dir)
        return lo

    def refresh(self):
        """Vom Schreib-Thread je Runde: Stand abgleichen und eine leere, große Datei verkleinern."""
        with self.lock:
            self._measure()
            if self._count == 0 and self._used > SHRINK_MIN:   # Löschen war nicht möglich (Datenträger voll)
                self._delete_done()
            if self._count or self._file < SHRINK_MIN or time.monotonic() < self._shrink_after:
                return
            before, t0 = self._file, time.monotonic()
            try:
                self.db.execute("VACUUM")   # leere Tabelle: kopiert nur wenige Seiten
                self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error as e:
                self._shrink_after = time.monotonic() + SHRINK_RETRY_S
                log.warning("Puffer-Datei %s ließ sich nicht verkleinern: %s", os.path.basename(self.path), e)
                return
            self._measure()
            log.info("Puffer-Datei %s verkleinert: %.0f MB freigegeben (%.1f s)", os.path.basename(self.path),
                     (before - self._file) / MB, time.monotonic() - t0)

    def _make_room(self, need: int) -> int:
        """Verwirft älteste Datensätze, bis `need` Byte in die erlaubte Größe passen; gibt die Anzahl zurück."""
        lo = self._measure()
        if self._used + need <= self.limit_bytes():
            return 0
        if self._space is not None and need > self._file - 8 * self._page + max(0, self._space[0] - self._space[1]):
            # auch ein leerer Puffer böte nicht genug Platz: nichts verwerfen, was gespeichert ist
            raise BufferFull("Zu wenig freier Speicherplatz auf dem Datenträger")
        slack = min(TRIM_SLACK, self.limit_bytes() * 0.05)
        dropped, until = 0, time.monotonic() + TRIM_MAX_S
        while self._count and self._used + need + slack > self.limit_bytes() and time.monotonic() < until:
            over = self._used + need + slack - self.limit_bytes()
            n = int(over / max(1.0, self._used / self._count)) + 1
            n = min(n, self._count, TRIM_CHUNK)
            self.db.execute("DELETE FROM q WHERE id < ?", (lo + n,))
            self.db.commit()
            dropped += n
            lo = self._measure()
        return dropped

    def put(self, records: list[dict]) -> int:
        """Speichert Datensätze, gibt die Zahl verworfener (älteste) zurück. Scheitert das Speichern
        (BufferFull, sqlite3.Error), ist keiner der neuen Datensätze gespeichert."""
        if not records:
            return 0
        rows = [(json.dumps(r, separators=(",", ":"), default=str),) for r in records]
        need = sum(len(r[0]) for r in rows) + ROW_OVERHEAD * len(rows)   # json.dumps liefert reines ASCII
        dropped = 0
        with self.lock:
            try:
                dropped = self._make_room(need)
                if self._space is not None and self._file - self._used + max(0, self._space[0] - self._space[1]) < need:
                    raise BufferFull("Zu wenig freier Speicherplatz auf dem Datenträger")
                self.db.executemany("INSERT INTO q(data) VALUES (?)", rows)
                self.db.commit()
            except Exception as e:
                self.db.rollback()
                e.dropped = dropped   # schon verworfene älteste Datensätze trotzdem zählen
                raise
            self._measure()
        return dropped

    def peek(self, n: int) -> tuple[list[int], list[dict]]:
        """Die ältesten n Datensätze lesen, ohne sie zu entfernen. Liefert (IDs, Datensätze)."""
        with self.lock:
            rows = self.db.execute("SELECT id, data FROM q WHERE id > ? ORDER BY id LIMIT ?", (self._done, n)).fetchall()
        return [r[0] for r in rows], [json.loads(r[1]) for r in rows]

    def remove_upto(self, last_id: int):
        """Datensätze bis last_id sind erledigt. Wirft nicht: Lässt sich gerade nicht löschen (Datenträger voll),
        werden sie übersprungen und später gelöscht, sonst landeten sie doppelt in der Datenbank."""
        with self.lock:
            self._done = max(self._done, last_id)
            self._delete_done()

    def _delete_done(self):
        """Erledigte Datensätze aus der Datei löschen. Schlägt das fehl, zählt _done weiter, sie werden also
        nicht noch einmal geschrieben."""
        try:
            self.db.execute("DELETE FROM q WHERE id <= ?", (self._done,))
            self.db.commit()
            self._measure()
            if self._count == 0:
                self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error as e:
            self.db.rollback()
            log.warning("Puffer-Datei %s: erledigte Datensätze nicht gelöscht: %s", os.path.basename(self.path), e)
            self._measure()

    def close(self):
        with self.lock:
            try:
                self.db.close()
            except Exception:
                pass
