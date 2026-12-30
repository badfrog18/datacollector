"""Werte von einer Datenbank in eine andere übernehmen, z. B. beim Umstieg von InfluxDB auf TimescaleDB.

Läuft im Hintergrund, während der Collector normal weiterschreibt. Die Quelle wird nur gelesen. Übernommen wird, was
der Collector geschrieben hat, auch von inzwischen gelöschten oder umbenannten Variablen. Fremde Daten in derselben
Datenbank bleiben außen vor. Wie die einzelnen Datenbanktypen ihre Werte ablegen, steht in app/migrate_io.py.

Keine doppelten Werte, auch nach Abbruch, Neustart oder zweitem Lauf:
* Der Zeitraum wird abschnittsweise kopiert, älteste Werte zuerst. Vor dem Schreiben eines Abschnitts liest der
  Collector, welche Werte (Zeit, Measurement, Verbindung, Feld, Tags) im Ziel schon stehen, und lässt sie aus.
* Fertige Abschnitte merkt er sich und fängt beim nächsten Lauf dahinter an. Das ist nötig, falls eine der
  Datenbanken ihre Werte inzwischen verdichtet hat: Rohwerte kämen sonst zu den Mittelwerten dazu.
* Die Verdichtung (app/retention.py) beider Datenbanken ruht während der Übernahme.

Keine fehlenden Werte: Die Quelle zählt jeden Abschnitt zuerst. Kommen weniger Werte an als gezählt, gilt der Abschnitt
als gescheitert und wird wiederholt.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
import time

from . import diag, store
from .influx3 import _FileLimit
from .retention import LOCATION_KEYS

log = logging.getLogger(__name__)

KEY = "migration"            # Einstellung mit dem laufenden bzw. letzten Auftrag
MARKS = "migration_marks"    # Einstellung: {Quelle+Ziel: {"from", "until"}} = fertig übernommener Zeitraum
DAY = 86400
MIN_STEP = 60                # kleinster Abschnitt (s)
MAX_ROWS = 150_000           # so viele Werte je Abschnitt (Arbeitsspeicher)
MAX_SECTION = 3_000_000      # Obergrenze auch beim kleinsten Abschnitt (50.000 Werte je Sekunde)
MAX_TEXT = 256 * 1048576     # Zeichen aller Texte eines Abschnitts
MARGIN_S = 60                # jüngste Werte auslassen: Sie stehen evtl. noch im Speicherpuffer des Ziels
OVERLAP_S = 3600             # der nächste Lauf prüft die letzte Stunde noch einmal (verspätet geschriebene Werte)
RETRIES = 8                  # Versuche je Abschnitt, dann bricht der Auftrag mit Fehler ab
RETRY_WAIT_S = 5             # Wartezeit nach dem ersten Fehlversuch, verdoppelt sich
RETRY_WAIT_MAX_S = 300
SQLITE_ROW = 30              # Bytes je Wert in der internen Datenbank

_lock = threading.Lock()
_preview_lock = threading.Lock()   # die Vorschau zählt beide Datenbanken ganz durch: nur eine gleichzeitig
_thread: threading.Thread | None = None
_stop = threading.Event()        # Abbruch durch den Benutzer oder Programmende
_shutdown = False                # Programmende: Auftrag bleibt „running“ und läuft nach dem Start weiter


class MigrationError(Exception):
    """Übernahme nicht möglich; der Text wird angezeigt."""


class MigrationBusy(MigrationError):
    """Es läuft schon eine Vorschau."""


# ================================================================== Auftrag
def _sig(t: dict) -> str:
    """Kennung des Speicherorts. Zeigt eine Datenbank inzwischen woanders hin, gilt der alte Stand nicht mehr."""
    loc = {k: str(t["params"].get(k) or "").strip() for k in LOCATION_KEYS}
    return hashlib.sha256(json.dumps([t["type"], loc], sort_keys=True).encode()).hexdigest()[:16]


def _pair(source: int, target: int) -> tuple[dict, dict]:
    """Beide Datenbanken laden und prüfen, ob die Übernahme zwischen ihnen geht."""
    from .targets import TARGET_TYPES
    src, dst = store.get_target(source), store.get_target(target)
    if not src or not dst or src["type"] not in TARGET_TYPES or dst["type"] not in TARGET_TYPES:
        raise MigrationError("Datenbank nicht gefunden")

    def loc(t):
        return [str(t["params"].get(k) or "").strip().lower() for k in LOCATION_KEYS]
    if src["id"] == dst["id"] or loc(src) == loc(dst):
        raise MigrationError("Quelle und Ziel sind dieselbe Datenbank")
    return src, dst


def state() -> dict:
    """Laufender bzw. letzter Auftrag; status: none, running, stopped, done, error."""
    st = store.get_setting(KEY, None)
    if not st:
        return {"status": "none"}
    span = st["end"] - st["start"]
    pct = 100.0 if st["status"] == "done" else round(100 * (st["pos"] - st["start"]) / span, 1) if span > 0 else 0.0
    out = {k: v for k, v in st.items() if k not in ("sig",)}
    for k in ("source", "target"):
        t = store.get_target(st[k])
        out[k + "_name"] = t["name"] if t else None
    return {**out, "pct": pct, "stopping": st["status"] == "running" and _stop.is_set()}


def busy(tid: int) -> bool:
    """Ist die Datenbank an einer laufenden Übernahme beteiligt? Dann ruht ihre Verdichtung."""
    if not (_thread and _thread.is_alive()):
        return False
    st = store.get_setting(KEY, None) or {}
    return st.get("status") == "running" and tid in (st.get("source"), st.get("target"))


def _start_time(dst: dict, since: float | None) -> float:
    """Frühester Zeitpunkt: Wunsch des Benutzers, aber nichts, was die Aufbewahrung des Ziels gleich löschen würde."""
    from . import retention
    a = max(0.0, float(since or 0))
    c = retention.cfg(dst["params"])
    if c["enabled"] and c["delete_days"]:
        a = max(a, time.time() - c["delete_days"] * DAY)
    return a


def _no_room(target, values: int) -> str | None:
    """Text, wenn die Werte voraussichtlich nicht in die interne Datenbank passen. Sie löschte sonst beim Übernehmen
    laufend die ältesten Werte, also genau die gerade kopierten."""
    room = target.room()
    if room is None or values * SQLITE_ROW <= room:
        return None
    return (f"Die Zieldatenbank ist zu klein: nötig etwa {math.ceil(values * SQLITE_ROW / 1048576)} MB, frei {room // 1048576} MB. "
            f"Höchstgröße erhöhen oder mit „Werte ab“ einen kürzeren Zeitraum wählen.")


def preview(source: int, target: int, since: float | None = None) -> dict:
    """Was übernommen würde. Liest nur."""
    if not _preview_lock.acquire(blocking=False):
        raise MigrationBusy("Es läuft schon eine Vorschau")
    try:
        return _preview(source, target, since)
    finally:
        _preview_lock.release()


def _preview(source: int, target: int, since: float | None) -> dict:
    from . import migrate_io, retention
    src, dst = _pair(source, target)
    names = migrate_io.Names()
    s, t = migrate_io.make(src, names), migrate_io.make(dst, names)
    try:
        a = _start_time(dst, since)
        keep = t.min_time()
        items = s.series(max(a, keep), time.time())
        values = sum(i["values"] for i in items)
        mark = (store.get_setting(MARKS, None) or {}).get(f"{_sig(src)}>{_sig(dst)}")
        done = mark["until"] if mark and mark["from"] <= a else None
        warnings = [w for w in [None if done else _no_room(t, values)] if w]
    finally:
        s.close()
        t.close()
    if retention.confirmed(dst) and (c := retention.cfg(dst["params"]))["enabled"]:
        warnings.append(f"Die Zieldatenbank fasst Werte nach {c['raw_days']} Tagen zu Mittelwerten zusammen, auch die übernommenen.")
    return {"series": items, "values": values, "first": min((i["first"] for i in items), default=None),
            "last": max((i["last"] for i in items), default=None), "done_until": done, "warnings": warnings}


def start(source: int, target: int, since: float | None = None, full: bool = False) -> dict:
    """Übernahme beginnen oder fortsetzen. full = auch schon fertige Abschnitte noch einmal vergleichen."""
    from . import retention
    from .targets import targets
    src, dst = _pair(source, target)
    with _lock:
        if _thread and _thread.is_alive():
            raise MigrationError("Es läuft schon eine Übernahme")
        if retention._running in (src["id"], dst["id"]):
            raise MigrationError("Gerade läuft die Verdichtung einer der beiden Datenbanken, bitte in ein paar Minuten erneut starten")
        # Werte aus dem Festplatten-Puffer landen erst später im Ziel. Die Übernahme sähe sie dort nicht und
        # schriebe sie ein zweites Mal.
        w = targets.workers.get(dst["id"])
        if w is not None and (w.fail_since or (w.disk is not None and len(w.disk))):
            raise MigrationError("Die Zieldatenbank schreibt gerade nicht oder arbeitet noch ihren Puffer ab, bitte danach erneut starten")
        sig = f"{_sig(src)}>{_sig(dst)}"
        a = _start_time(dst, since)
        mark = (store.get_setting(MARKS, None) or {}).get(sig)
        begin = a
        if mark and mark["from"] <= a and not full:
            begin = max(a, mark["until"] - OVERLAP_S)
        end = float(int(time.time() - MARGIN_S))
        store.set_setting(KEY, {"status": "running", "source": src["id"], "target": dst["id"], "sig": sig, "since": a, "full": bool(full),
                                "start": min(begin, end), "end": end, "pos": min(begin, end), "located": False,
                                "read": 0, "written": 0, "existing": 0, "rejected": 0, "error": None, "warning": None,
                                "started": time.time(), "finished": None})
        _launch()
    return state()


def stop_job() -> dict:
    """Vom Benutzer angehalten; ein neuer Start macht an derselben Stelle weiter."""
    _stop.set()
    t = _thread
    if t and t.is_alive():
        t.join(5)
    return state()


def _launch():
    global _thread
    _stop.clear()
    _thread = threading.Thread(target=_run, name="migration", daemon=True)
    _thread.start()


def start_service():
    """Beim Programmstart: einen unterbrochenen Auftrag fortsetzen."""
    global _shutdown
    _shutdown = False
    if (store.get_setting(KEY, None) or {}).get("status") == "running":
        log.info("Übernahme alter Werte wird fortgesetzt")
        with _lock:
            _launch()


def stop_service():
    """Beim Beenden: Der Auftrag bleibt offen. Kurz warten, damit der laufende Schreibvorgang noch fertig wird."""
    global _shutdown
    _shutdown = True
    _stop.set()
    if _thread and _thread.is_alive():
        _thread.join(10)


def _mark(st: dict):
    """Fertigen Zeitraum merken. Lückenlos ist er nur, wenn der Auftrag am bisherigen Stand anschließt."""
    marks = store.get_setting(MARKS, None) or {}
    m = marks.get(st["sig"])
    if m and st["start"] <= m["until"] and st["pos"] >= m["from"]:
        m = {"from": min(m["from"], st["since"]), "until": max(m["until"], st["pos"])}
    else:
        m = {"from": st["since"], "until": st["pos"]}
    store.set_setting(MARKS, {**marks, st["sig"]: m})


def _err(e: Exception, *cfgs) -> str:
    """Fehlertext ohne Zugangsdaten."""
    msg = str(e).splitlines()[0] if str(e) else ""
    msg = diag.redact(msg if isinstance(e, MigrationError) else f"{type(e).__name__}: {msg}")
    for t in cfgs:
        for k in ("token", "password"):
            sec = str(((t or {}).get("params") or {}).get(k) or "")
            if len(sec) >= 4:
                msg = msg.replace(sec, "***")
    return msg[:400]


def _run():
    """Thread: Abschnitt für Abschnitt kopieren, Stand nach jedem Abschnitt speichern."""
    from . import migrate_io
    st = store.get_setting(KEY)
    src = dst = tgt = source = names = None
    tries, step = 0, DAY
    try:
        while True:
            if _stop.is_set():
                if not _shutdown:
                    st.update(status="stopped", finished=time.time())
                break
            try:
                # Bei jedem Abschnitt neu prüfen: Die Datenbank kann inzwischen geändert oder gelöscht sein
                s2, d2 = _pair(st["source"], st["target"])
                if f"{_sig(s2)}>{_sig(d2)}" != st["sig"]:
                    raise MigrationError("Die Einstellungen einer der beiden Datenbanken wurden geändert, bitte neu starten")
                if tgt is None or s2["params"] != src["params"] or d2["params"] != dst["params"]:
                    for x in (source, tgt):
                        if x is not None:
                            x.close()
                    src, dst = s2, d2
                    names = migrate_io.Names()
                    source, tgt = migrate_io.make(src, names), migrate_io.make(dst, names)
                if not st["located"]:
                    # Anfang suchen, damit nicht jeder leere Tag seit 1970 einzeln abgefragt wird
                    lo = max(st["start"], tgt.min_time())
                    first = source.first(lo, st["end"]) if lo < st["end"] else None
                    st["start"] = st["pos"] = float(int(first)) if first is not None else st["end"]
                    # Im Ziel fehlt meist alles, außer beim erneuten Vergleichen
                    if not st.get("full") and tgt.room() is not None:
                        n = sum(i["values"] for i in source.series(st["start"], st["end"]))
                        if why := _no_room(tgt, n):
                            raise MigrationError(why)
                    st["located"] = True
                    store.set_setting(KEY, st)
                if st["pos"] >= st["end"]:
                    st.update(status="done", finished=time.time(), error=None)
                    break
                a, b = st["pos"], min(st["pos"] + step, st["end"])
                try:
                    n = source.count(a, b)
                    most = max(n, tgt.count(a, b)) if n else 0   # auch die vorhandenen Werte müssen in den Speicher passen
                    if most > MAX_ROWS and step > MIN_STEP:
                        step = max(MIN_STEP, int(min(step, b - a) * MAX_ROWS / most * 0.8))
                        continue
                    r = _copy(source, tgt, names, a, b, n, most) if n else {}
                except _FileLimit:   # InfluxDB 3 Core: zu viele Dateien im Abschnitt
                    if step <= MIN_STEP:
                        raise
                    step = max(MIN_STEP, step // 4)
                    continue
                if r is None:   # angehalten; der angefangene Abschnitt wird beim nächsten Mal abgeglichen
                    continue
                for k, x in r.items():
                    if k == "why":
                        st["warning"] = x or st["warning"]
                    else:
                        st[k] += x
                st.update(pos=b, error=None)
                tries = 0
                store.set_setting(KEY, st)
                _mark(st)
                if most < MAX_ROWS // 3:
                    step = min(DAY, step * 2)
            except MigrationError:
                raise
            except Exception as e:  # noqa: BLE001 - z. B. Datenbank kurz weg: später noch einmal
                tries += 1
                msg = _err(e, src, dst)
                log.warning("Übernahme alter Werte, Versuch %d von %d: %s", tries, RETRIES, msg)
                for x in (source, tgt):
                    if x is not None:
                        x.close()
                src = dst = source = tgt = None   # neu verbinden
                if tries >= RETRIES:
                    raise MigrationError(msg) from e
                st["error"] = msg
                store.set_setting(KEY, st)
                _stop.wait(min(RETRY_WAIT_MAX_S, RETRY_WAIT_S * 2 ** (tries - 1)))
    except Exception as e:  # noqa: BLE001
        st.update(status="error", error=_err(e, src, dst), finished=time.time())
        log.error("Übernahme alter Werte abgebrochen: %s", st["error"])
    finally:
        for x in (source, tgt):
            if x is not None:
                x.close()
        store.set_setting(KEY, st)
    if st["status"] == "done":
        log.info("Übernahme alter Werte fertig: %d gelesen, %d geschrieben, %d schon vorhanden, %d abgelehnt",
                 st["read"], st["written"], st["existing"], st["rejected"])
    if st["status"] != "running":
        _after(st)


def _after(st: dict):
    """Verdichtung und Größenmessung des Ziels auf die neuen alten Werte einstellen."""
    from . import retention, usage
    try:
        if st["written"]:
            rs = retention.state(st["target"])
            rs["wm"] = {}   # ganzer Zeitraum erneut prüfen, sonst blieben die übernommenen Rohwerte liegen
            retention._save_state(st["target"], rs)
            usage.forget(st["target"])   # der Sprung ist kein tägliches Wachstum
            usage.refresh(st["target"])
    except Exception as e:  # noqa: BLE001 - die Werte sind übernommen
        log.warning("Übernahme alter Werte, Abschluss: %s", _err(e))


def _convert(v, kind: str | None, is_bool: bool):
    """Wert in den Datentyp bringen, den das Ziel verlangt; None = geht nicht."""
    if kind is None:
        kind = "bool" if is_bool and v in (0, 1) else "text" if isinstance(v, str) else "bool" if isinstance(v, bool) else "num"
    try:
        if kind == "text":
            return v if isinstance(v, str) else ("true" if v else "false") if isinstance(v, bool) else repr(v)
        if kind == "bool":
            return bool(v) if v in (0, 1) else {"true": True, "false": False}.get(v.lower()) if isinstance(v, str) else None
        f = float(v.replace(",", ".") if isinstance(v, str) else v)   # Zahlen immer als Kommazahl wie im Collector
        if not math.isfinite(f) or (kind == "int" and f != int(f)):
            return None
        return int(f) if kind == "int" else f
    except (ValueError, OverflowError):
        return None


def _copy(source, tgt, names, a: float, b: float, expected: int, most: int) -> dict | None:
    """Einen Abschnitt übernehmen. None = angehalten. expected = Werte in der Quelle, most = in Quelle oder Ziel."""
    def limit(n):   # der Abschnitt liegt im Speicher; die Zahl der Werte bestimmt die Gegenstelle
        if n > 2 * most + MAX_ROWS:
            raise RuntimeError("Die Datenbank liefert viel mehr Werte, als sie gezählt hat")
        if n > MAX_SECTION or text > MAX_TEXT:
            raise RuntimeError("Zu viele Daten in einem Abschnitt für die Übernahme")

    def inside(ts):   # Zeitpunkte bestimmt die Gegenstelle; andere als gefragt überschrieben fremde Werte (1 s Rundung)
        if not a * 1000 - 1000 <= ts <= b * 1000 + 1000:
            raise RuntimeError("Die Datenbank liefert Werte außerhalb des gefragten Zeitraums")
    text = 0
    names._live()
    have, types, keys = set(), {}, {}
    for ts, meas, conn, field, val, tags, _ in tgt.values(a, b):
        sk = (meas, conn, field, tags)
        k = keys.get(sk)
        if k is None:
            k = keys[sk] = tgt.key(meas, conn, field, tags)
        have.add((ts, k))
        limit(len(have))
        text += len(val) if isinstance(val, str) else 0
        types.setdefault((meas, field), set()).add(type(val))
    tgt.prepare(types)
    new, read, unfit, why = [], 0, 0, None
    series: dict[tuple, tuple] = {}   # was für alle Werte einer Reihe gleich ist, nur einmal bestimmen
    for ts, meas, conn, field, val, raw_tags, unit in source.values(a, b):
        read += 1
        limit(read)
        inside(ts)
        text += len(val) if isinstance(val, str) else 0
        sk = (meas, conn, field, raw_tags, unit)
        hit = series.get(sk)
        if hit is None:
            tags = {"connection": conn, **dict(raw_tags)}
            tag_unit = tags.pop("unit", None) if conn not in names.own_unit else None
            hit = series[sk] = (tags, unit or tag_unit or names.units.get((conn, field), ""), tgt.key(meas, conn, field, raw_tags),
                                tgt.kind(meas, conn, field), (conn, field) in names.bools)
        tags, u, key, kind, is_bool = hit
        if (ts, key) in have:
            continue
        have.add((ts, key))
        v = _convert(val, kind, is_bool)
        if v is None:
            unfit, why = unfit + 1, f"„{field}“ hat im Ziel einen anderen Datentyp"
            continue
        new.append((ts, meas, field, v, tags, u))
    if read < expected:
        raise RuntimeError(f"Die Quelle hat nur {read} von {expected} Werten geliefert")
    written, rejected = 0, unfit
    for recs, n in _batches(tgt, new):
        if _stop.is_set():
            return None
        t0 = time.monotonic()
        bad, w = tgt.write(recs)
        bad = min(bad, n)
        written, rejected, why = written + n - bad, rejected + bad, w or why
        _stop.wait(min(1.0, (time.monotonic() - t0) * 0.2))   # Lesezyklen und laufendes Schreiben gehen vor
    tgt.after(b)
    return {"read": read, "existing": read - len(new) - unfit, "written": written, "rejected": rejected, "why": why}


def _batches(tgt, new: list[tuple]):
    """Datensätze in Stapeln: (Datensätze, Anzahl Werte). Datenbanken mit einer Spalte je Variable bekommen alle Werte
    eines Zeitpunkts zusammen, sonst entstünde je Wert eine eigene Zeile."""
    if tgt.merge:
        groups: dict[tuple, dict] = {}
        ids: dict[int, tuple] = {}
        with_unit = bool(tgt.cfg["params"].get("unit_tag"))
        for ts, meas, field, v, tags, u in new:
            tk = ids.get(id(tags))
            if tk is None:
                tk = ids[id(tags)] = tuple(sorted(tags.items()))
            g = groups.setdefault((ts, meas, tk, u if with_unit else ""),
                                  {"measurement": meas, "tags": tags, "fields": {}, "ts_ms": ts, "unit": u})
            g["fields"][field] = v
        recs = [groups[k] for k in sorted(groups, key=lambda k: k[0])]
    else:
        recs = [{"measurement": m, "tags": tags, "fields": {f: v}, "ts_ms": ts, "unit": u} for ts, m, f, v, tags, u in new]
    part, n = [], 0
    for r in recs:
        part.append(r)
        n += len(r["fields"])
        if n >= tgt.batch:
            yield part, n
            part, n = [], 0
    if part:
        yield part, n
