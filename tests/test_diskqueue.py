"""Festplatten-Puffer: Größe, freier Speicherplatz, Verkleinern, Start mit vorhandener Datei."""
import json
import logging
import os
import sqlite3
import sys
import time
from collections import namedtuple

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import diskqueue as DQ, store, targets as T  # noqa: E402
from app.diskqueue import MB, BufferFull, DiskQueue  # noqa: E402

Usage = namedtuple("Usage", "total used free")


def recs(a, b, size=100):
    return [{"i": i, "x": "a" * size} for i in range(a, b)]


def ids(q, n=10**6):
    return [r["i"] for r in q.peek(n)[1]]


@pytest.fixture
def disk(monkeypatch):
    """Freier Platz auf dem (gedachten) 100-GB-Datenträger in MB, änderbar."""
    state = {"free": 50_000}
    monkeypatch.setattr(DQ.shutil, "disk_usage", lambda p: Usage(100_000 * MB, 0, int(state["free"] * MB)))
    return state


@pytest.fixture
def q(tmp_path, disk):
    x = DiskQueue(str(tmp_path / "p" / "ziel_1.db"), 10)
    yield x
    x.close()


def old_file(path, n, first=1):
    """Datei wie von v0.29 angelegt."""
    c = sqlite3.connect(path)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE q (id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL)")
    c.executemany("INSERT INTO q(data) VALUES (?)", [(json.dumps(r),) for r in recs(0, n)])
    c.execute("DELETE FROM q WHERE id IN (SELECT id FROM q ORDER BY id LIMIT ?)", (first - 1,))
    c.commit()
    c.close()


def test_existing_file_keeps_records(tmp_path, disk):
    p = str(tmp_path / "ziel_1.db")
    old_file(p, 1000, first=301)
    q = DiskQueue(p, 10)
    assert len(q) == 700 and ids(q) == list(range(300, 1000))
    q.put(recs(1000, 1010))
    assert len(q) == 710
    q.close()
    q = DiskQueue(p, 10)
    assert len(q) == 710 and ids(q)[-1] == 1009
    q.close()


def test_start_does_not_scan(tmp_path, disk):
    """Anzahl beim Start ohne Lesen der Tabelle: MIN/MAX je per Index, kein SCAN über alle Zeilen."""
    p = str(tmp_path / "ziel_1.db")
    old_file(p, 200_000)
    q = DiskQueue(p, 100)
    steps = []
    q.db.set_progress_handler(lambda: steps.append(1), 100)
    q._measure()
    q.db.set_progress_handler(None, 0)
    assert len(q) == 200_000 and len(steps) < 10
    q.close()


def test_size_limit_drops_oldest(q):
    n = dropped = 0
    for _ in range(40):
        dropped += q.put(recs(n, n + 5000))
        n += 5000
        assert q.used_bytes() <= 10.5 * MB
    left = ids(q)
    assert dropped > 0 and len(left) == len(q) == n - dropped and left == list(range(dropped, n))
    assert not q.disk_limited()


def test_reserve_limits_growth(q, disk):
    q.max_bytes = 1000 * MB
    disk["free"] = DQ.RESERVE_MB + 3   # nur 3 MB über der Reserve
    n = dropped = 0
    while dropped == 0 and n < 200_000:
        before = q.file_bytes()
        dropped = q.put(recs(n, n + 5000))
        n += 5000
        disk["free"] -= (q.file_bytes() - before) / MB
    assert dropped and q.disk_limited() and disk["free"] >= DQ.RESERVE_MB - 1
    assert ids(q)[-1] == n - 1   # die neuesten sind da
    # andere Programme belegen den Rest: vorhandene Datensätze bleiben, neue ersetzen nur die ältesten
    disk["free"] = 0
    c = len(q)
    q.put(recs(n, n + 1000))
    assert len(q) > c * 0.8 and ids(q)[-1] == n + 999


def test_no_space_at_all_raises_and_stores_nothing(q, disk):
    disk["free"] = 100
    with pytest.raises(BufferFull):
        q.put(recs(0, 1000))
    assert len(q) == 0
    disk["free"] = 5000
    q.put(recs(0, 1000))
    assert len(q) == 1000


def test_small_file_on_full_disk_keeps_stored_records(q, disk):
    """Passt der neue Stapel auch in den geleerten Puffer nicht: nichts verwerfen."""
    q.put(recs(0, 1000))
    disk["free"] = DQ.RESERVE_MB - 10
    for _ in range(3):
        with pytest.raises(BufferFull) as e:
            q.put(recs(1000, 6000))
        assert e.value.dropped == 0
    assert ids(q) == list(range(1000))
    disk["free"] = 5000
    q.put(recs(1000, 6000))
    assert ids(q) == list(range(6000))


def test_failed_insert_rolls_back(q):
    q.put(recs(0, 10))
    q.db.execute("CREATE TRIGGER bad BEFORE INSERT ON q WHEN new.data LIKE '%\"i\":15,%' BEGIN SELECT RAISE(ABORT, 'x'); END")
    with pytest.raises(sqlite3.Error):
        q.put(recs(10, 20))
    q.db.execute("DROP TRIGGER bad")
    q.put(recs(20, 25))
    assert ids(q) == [*range(10), *range(20, 25)] and len(q) == 15


def test_shrinks_when_empty(tmp_path, disk):
    p = str(tmp_path / "ziel_1.db")
    q = DiskQueue(p, 200)
    q.put(recs(0, 50_000, 1000))
    q.refresh()
    assert os.path.getsize(p) > 32 * MB and len(q) == 50_000   # nicht leer: unverändert
    last = q.peek(50_000)[0][-1]
    q.remove_upto(last)
    q.refresh()
    assert os.path.getsize(p) < 1 * MB and len(q) == 0
    q.put(recs(0, 3))
    assert q.peek(1)[0][0] == last + 1 and len(q) == 3   # Ids laufen weiter
    q.close()


def test_old_large_empty_file_shrinks(tmp_path, disk):
    p = str(tmp_path / "ziel_1.db")
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE q (id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL)")
    c.executemany("INSERT INTO q(data) VALUES (?)", [("x" * 1000,)] * 50_000)
    c.commit()
    c.execute("DELETE FROM q")
    c.commit()
    c.close()
    assert os.path.getsize(p) > 32 * MB
    q = DiskQueue(p, 200)
    q.refresh()
    assert os.path.getsize(p) < 1 * MB
    q.close()


def test_failed_delete_does_not_repeat_records(q):
    q.put(recs(0, 100))
    q.db.execute("CREATE TRIGGER bad BEFORE DELETE ON q BEGIN SELECT RAISE(ABORT, 'disk full'); END")
    q.remove_upto(q.peek(40)[0][-1])   # wirft nicht
    assert ids(q) == list(range(40, 100)) and len(q) == 60
    q.db.execute("DROP TRIGGER bad")
    q.remove_upto(q.peek(10)[0][-1])
    assert len(q) == 50 and q.db.execute("SELECT COUNT(*) FROM q").fetchone()[0] == 50


# ---------- Worker ----------
class DownTarget(T.Target):
    type_id = "down"
    label = "Down"
    up = False
    got: list = []

    def write(self, records):
        if not type(self).up:
            raise OSError("Ziel weg")
        self.got.extend(records)

    def close(self):
        pass


@pytest.fixture
def worker(tmp_path, monkeypatch, disk):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "c.db"))
    monkeypatch.setattr(T, "buffer_settings", lambda: {"max_mb": 50, "warn_pct": 80})
    monkeypatch.setitem(T.TARGET_TYPES, "down", DownTarget)
    monkeypatch.setattr(T.TargetWorker, "_run", lambda self: None)
    monkeypatch.setattr(DownTarget, "up", False)
    monkeypatch.setattr(DownTarget, "got", [])
    w = T.TargetWorker({"id": 991, "name": "D", "type": "down", "params": {}})
    yield w
    w.disk.close()


def test_worker_keeps_values_in_memory_when_disk_full(worker, disk, caplog):
    disk["free"] = 10
    worker.add(recs(0, 500))
    with caplog.at_level(logging.WARNING):
        worker._spill_memory()
        worker.add(recs(500, 600))
        worker._disk_pause = 0
        worker._spill_memory()
    assert [r["i"] for r in worker.buffer] == list(range(600)) and worker.status["dropped"] == 0
    assert sum("Festplatten-Puffer" in r.message for r in caplog.records) == 1   # nicht bei jedem Versuch
    assert not worker._disk_usable()
    disk["free"] = 50_000
    worker._disk_pause = 0
    worker._spill_memory()
    assert len(worker.disk) == 600 and not worker.buffer
    DownTarget.up = True
    worker.flush()
    assert [r["i"] for r in DownTarget.got] == list(range(600))


def test_worker_memory_limit_without_disk_spares_inflight(worker, monkeypatch):
    monkeypatch.setattr(T, "MEM_MAX", 10)
    monkeypatch.setattr(T, "MEM_HARD_MAX", 30)
    worker._disk_pause = time.monotonic() + 100
    worker.add(recs(0, 90))
    worker._inflight = 5
    worker.add(recs(90, 120))
    got = [r["i"] for r in worker.buffer]
    assert got == [*range(5), *range(25, 120)] and worker.status["dropped"] == 20


def test_snapshot_uses_real_limit(worker, disk):
    worker.disk.put(recs(0, 50_000))
    s = worker.snapshot()
    assert s["buffer_max_mb"] == s["buffer_limit_mb"] == 50 and not s["buffer_disk_limited"]
    low = s["buffer_pct"]
    disk["free"] = DQ.RESERVE_MB
    worker.disk.refresh()
    s = worker.snapshot()
    assert s["buffer_max_mb"] == 50 and s["buffer_disk_limited"] and s["buffer_pct"] > 95 > low
