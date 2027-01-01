"""Pro Verbindung ein Worker-Thread: verbinden, zyklisch lesen, Punkte an den InfluxWriter geben."""
from __future__ import annotations

import collections
import logging
import math
import statistics
import threading
import time
from datetime import datetime, timezone

from . import condition, diag, eventlog, meter, store, units
from .targets import targets
from .plugins import REGISTRY

log = logging.getLogger(__name__)


# Aufrufe f(vid, wert, ts) für jeden gelesenen gültigen Wert (Anomalie-Erkennung: Schaltspiele).
# Müssen schnell sein und dürfen nicht werfen.
VALUE_HOOKS: list = []


# Grenzen für Structs/Arrays: Ein defektes oder feindliches Gerät könnte sonst beliebig viele Felder und damit
# Zeitreihen anlegen. Gezählt werden alle Feldnamen, die eine Variable seit dem Start der Verbindung geliefert hat.
MAX_FIELDS = 5000
MAX_FIELD_NAME = 500


# Verbindungsstatus (Variable mit kind "status"): höchstens ein Wert je Sekunde, und nach einem langen Timeout höchstens
# so viele Nullen auf einmal nachtragen.
STATUS_MIN_S = 1.0
STATUS_MAX_FILL = 1000

# Ein Lesevorgang ohne Antwort gilt nach HANG_S als hängend, bei langsamen Geräten erst nach dem Dreifachen der üblichen
# Dauer. Der erste nach dem Verbinden und das Laden der Symboltabelle dürfen länger dauern.
HANG_S = 5.0
HANG_FIRST_S = 30.0
HANG_LOADING_S = 60.0
WATCH_S = 1.0


def _finite(val):
    """Zahl, die in eine Gleitkommazahl passt? JSON erlaubt beliebig lange Ganzzahlen; float(10**400) wirft."""
    return not isinstance(val, int) or isinstance(val, bool) or val.bit_length() < 1024


def _to_field_value(val):
    """Gelesenen Wert in einen Typ wandeln, den alle Datenbanken speichern können."""
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        # immer float: verhindert InfluxDB-Typkonflikte (z. B. MQTT liefert mal "21", mal "21.4")
        return float(val)
    if isinstance(val, datetime):
        return val.isoformat()
    return str(val)


def _apply_scale(val, var):
    """Faktor und Offset der Variable anwenden; Text und Bool bleiben unverändert."""
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return val
    scale, offset = var.get("scale", 1) or 1, var.get("offset", 0) or 0
    if scale == 1 and offset == 0:
        return val
    try:
        return val * scale + offset
    except OverflowError:   # Ganzzahl mal Faktor passt nicht mehr in eine Gleitkommazahl
        return math.inf


def flatten(prefix, val):
    """Structs/Arrays (dict/list) in einzelne Felder zerlegen."""
    if isinstance(val, dict):
        for k, v in val.items():
            yield from flatten(f"{prefix}.{k}", v)
    elif isinstance(val, (list, tuple)):
        for i, v in enumerate(val):
            yield from flatten(f"{prefix}[{i}]", v)
    else:
        yield prefix, val


class Worker:
    """Eine laufende Verbindung: eigener Thread, der verbindet, zyklisch liest und Werte weitergibt.
    Bearbeitet der Benutzer die Verbindung, ersetzt der Manager den Worker durch einen neuen."""

    def __init__(self, conn: dict):
        self.conn = conn
        self.cid = conn["id"]
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name=f"conn-{self.cid}", daemon=True)
        self.state = {"state": "gestartet", "error": None, "last_read": None, "cycles": 0,
                      "read_ms": None, "info": {}}
        self.values: dict[int, dict] = {}
        self.last_written: dict[int, tuple] = {}  # vid -> (wert, zeitpunkt) für "nur bei Änderung"
        self.cond = condition.Evaluator()  # bedingtes Aufzeichnen
        self.fields: dict[int, set] = {}  # vid -> bisher gelieferte Feldnamen (nur Structs/Arrays)
        self._fields_warned: set[int] = set()
        self.due: dict[int, float] = {}  # vid -> nächste fällige Abfrage (monotonic), Intervall je Variable
        self._status: tuple[int, float] | None = None   # zuletzt geschriebener Verbindungsstatus (1/0, Zeitpunkt)
        self._busy: dict | None = None   # laufendes plugin.read(): Beginn (mono, wall), schon gemeldet (hung)
        self._first_read = True          # seit dem Verbinden noch nichts gelesen
        self._watch_lock = threading.RLock()   # _busy und _status: Lese-Thread und Wächter
        self.hist = new_hist()  # Diagnose: Fehlerverlauf, Lesedauern, Neuverbindungen (vom Manager über Neustarts gehalten)
        self.plugin = None

    def start(self):
        self.thread.start()

    def stop(self):
        """Nur das Ende anfordern. Auf den Thread wird nicht gewartet, er kann noch in einem Netzwerk-Timeout
        stecken."""
        self._stop.set()

    def _connect(self):
        """Plugin neu erzeugen und verbinden. Fehler gehen an _run, das dann mit wachsender Pause wiederholt."""
        cls = REGISTRY[self.conn["type"]]
        self.plugin = cls(self.conn["params"])
        self.state["state"] = "verbinde"
        self._first_read = True
        self.plugin.connect()
        try:
            self.state["info"] = self.plugin.info()
        except Exception:
            self.state["info"] = {}
        self.state.update(state="verbunden", error=None)
        h = self.hist
        if h["lost"]:  # nach einem Fehler wieder verbunden (Neustart nach Bearbeiten zählt nicht)
            h["reconnects"] += 1
            h["lost"] = False
        h["connected_since"] = time.time()
        log.info("[%s] verbunden", self.conn["name"])

    def _disconnect(self):
        """Verbindung trennen, Fehler dabei sind egal: Die Gegenstelle ist oft schon weg."""
        if self.plugin:
            try:
                self.plugin.disconnect()
            except Exception:
                pass
        self.plugin = None

    def _run(self):
        """Hauptschleife des Threads. Bei Fehlern wird getrennt und neu verbunden, die Pause verdoppelt sich
        bis 60 s."""
        backoff = 2
        read_backoff = 2
        interval = max(0.1, float(self.conn.get("interval_s") or 5))
        while not self._stop.is_set():
            if self.plugin is None:
                started = time.time()
                try:
                    self._connect()
                    backoff = 2
                    if self._status and not self._status[0]:
                        self._status_down(started)   # bis hierher ging das Lesen noch nicht
                except Exception as e:
                    self._disconnect()
                    self.state.update(state="fehler", error=diag.redact(f"Verbindung: {e}"))
                    note_error(self.hist, self.state["error"])
                    log.warning("[%s] Verbindungsfehler: %s (nächster Versuch in %ss)", self.conn["name"], diag.redact(e), backoff,
                                extra=diag.IN_LOG)
                    self._problem(self.state["error"])
                    self._status_down(started)
                    self._stop.wait(backoff)
                    backoff = min(backoff * 2, 60)
                    continue
            t0, started = time.monotonic(), time.time()
            try:
                did_read = self._cycle()
            except Exception as e:
                self.state.update(state="fehler", error=diag.redact(f"Lesen: {e}"))
                note_error(self.hist, self.state["error"])
                self.hist.update(connected_since=None, lost=True)
                log.warning("[%s] Lesefehler, verbinde in %ss neu: %s", self.conn["name"], read_backoff, diag.redact(e),
                            extra=diag.IN_LOG)
                self._problem(self.state["error"])
                self._disconnect()
                self._status_down(started)
                # Pause, sonst wird das Gerät bei dauerhaftem Lesefehler im Dauerfeuer abgefragt
                self._stop.wait(max(interval, read_backoff))
                read_backoff = min(read_backoff * 2, 60)
                continue
            read_backoff = 2
            eventlog.LOG.resolved("verbindung", self.cid)
            if did_read is not False:
                self.state["read_ms"] = round((time.monotonic() - t0) * 1000, 1)
                self.hist["read_ms"].append(self.state["read_ms"])
            self._stop.wait(next_wait(self.due, interval))
        self._disconnect()
        self.hist["connected_since"] = None
        self.state["state"] = "gestoppt"

    def _problem(self, msg: str, var: dict | None = None):
        """Fehler der Verbindung oder einer Variable ins dauerhafte Log. Nicht mehr nach stop(): Der Manager hat die
        Einträge dann schon beendet, dieser hier bliebe sonst für immer offen."""
        if self._stop.is_set():
            return
        eventlog.LOG.problem("verbindung", self.cid, self.conn["name"], msg, level="warn" if var else "error",
                             vid=var["id"] if var else None, variable=var["name"] if var else "")

    def _read(self, flat_vars: list[dict]) -> dict:
        """plugin.read(), vom Wächter beobachtet (watch)."""
        with self._watch_lock:
            self._busy = {"mono": time.monotonic(), "wall": time.time(), "hung": False}
        try:
            results = self.plugin.read(flat_vars)
            self._first_read = False
            return results
        finally:
            with self._watch_lock:   # danach ändert der Wächter den Zustand nicht mehr
                self._busy = None

    def _hang_limit(self) -> float:
        """Ab wann (s) ein Lesevorgang als hängend gilt."""
        if getattr(self.plugin, "loading", False):
            return HANG_LOADING_S
        ms = list(self.hist["read_ms"])
        usual = 3 * statistics.median(ms) / 1000 if ms else 0   # Median: ein einzelner Hänger hebt die Grenze nicht
        return max(HANG_FIRST_S if self._first_read else HANG_S, usual)

    def watch(self):
        """Jede Sekunde aus dem Wächter-Thread: hängendes Lesen gleich melden, statt auf das Zeitlimit zu warten (manche
        Geräte antworten danach doch noch, dann gäbe es gar keine Meldung), und während eines Ausfalls den
        Verbindungsstatus 0 fortschreiben."""
        with self._watch_lock:
            if self._stop.is_set():
                return
            b = self._busy
            if b and not b["hung"]:
                limit = self._hang_limit()
                if time.monotonic() - b["mono"] > limit:
                    b["hung"] = True
                    msg = f"Lesen hängt: seit mehr als {limit:.0f} s keine Antwort"
                    self.state.update(state="fehler", error=msg)
                    note_error(self.hist, msg)
                    log.warning("[%s] %s", self.conn["name"], msg, extra=diag.IN_LOG)
                    self._problem(msg)
                    self._status_down(b["wall"])
                    return
            if self._status and not self._status[0]:
                self._status_down(time.time())

    def _status_vars(self) -> list[dict]:
        """Aktive Variablen für den Verbindungsstatus, leer = wird nicht aufgezeichnet."""
        return [v for v in store.list_variables(self.cid, only_enabled=True) if store.is_status(v)]

    def _status_step(self) -> float:
        """Abstand der Nullen während eines Ausfalls."""
        return max(STATUS_MIN_S, float(self.conn.get("interval_s") or 5))

    def _status_records(self, val: int, times: list[float]) -> list[dict]:
        """Verbindungsstatus zu diesen Zeitpunkten als Datensätze. „Nur bei Änderung“ und „Aufzeichnen nur wenn“ gelten
        hier nicht: Ein fehlender Statuswert soll immer heißen, dass der Collector nicht lief."""
        variables = self._status_vars()
        if not variables or not times or self._stop.is_set():   # nach stop() schreibt schon der Nachfolger
            return []
        self._status = (val, times[-1])
        out = []
        for v in variables:
            self.values[v["id"]] = {"value": float(val), "error": None, "ts": times[-1]}
            for ts in times:
                self._value_hooks(v["id"], float(val), ts)
                out.append(self._record(v, {v["name"]: float(val)}, int(ts * 1000)))
        return out

    def _status_zeros(self, since: float, until: float) -> list[dict]:
        """Status 0 im Abfragetakt, von „since“ (Beginn des gescheiterten Versuchs) bis „until“, ohne schon geschriebene.
        So stimmen die Zeitpunkte auch, wenn das Gerät erst nach einem Timeout als ausgefallen gilt."""
        now, step = until, self._status_step()
        t = self._status[1] + step if self._status and not self._status[0] else since
        if t > now + step:   # Uhr wurde zurückgestellt
            t = now
        t = max(t, now - STATUS_MAX_FILL * step)
        times = []
        while t <= now:
            times.append(t)
            t += step
        return self._status_records(0, times)

    def _status_down(self, since: float):
        """Status 0 von „since“ bis jetzt schreiben."""
        with self._watch_lock:
            records = self._status_zeros(since, time.time())
            if records:
                targets.dispatch(self.conn.get("targets") or [], records)

    @staticmethod
    def _value_hooks(vid, val, ts):
        """Gelesenen Wert an die Überwachung geben. Sie darf das Lesen nie stören."""
        for hook in VALUE_HOOKS:
            try:
                hook(vid, val, ts)
            except Exception as e:
                log.debug("Wert-Hook: %s", e)

    def _record(self, v, fields: dict, ts_ms: int) -> dict:
        """Datensatz für die Datenbanken, Measurement und Tags der Variable vor denen der Verbindung."""
        tags = {"connection": self.conn["name"], **(self.conn.get("tags") or {}), **(v.get("tags") or {})}
        rec = {
            "measurement": v.get("measurement") or self.conn.get("measurement") or self.conn["name"],
            "tags": {k: str(tv) for k, tv in tags.items()},
            "fields": fields,
            "ts_ms": ts_ms,
        }
        if v.get("unit"):
            rec["unit"] = v["unit"]   # Ziele entscheiden selbst, ob/wie sie die Einheit schreiben
        return rec

    def _should_write(self, v, val, now) -> bool:
        """„Nur bei Änderung schreiben“: True, wenn sich der Wert über das Totband hinaus geändert hat oder
        der regelmäßige Schreibvorgang (heartbeat) fällig ist."""
        on_change, deadband, heartbeat = write_policy(self.conn, v)
        last = self.last_written.get(v["id"])
        if on_change and last is not None and not changed(last[0], val, deadband) \
                and not (heartbeat > 0 and now - last[1] >= heartbeat):
            return False
        self.last_written[v["id"]] = (val, now)
        return True

    def _struct_fields(self, v, raw) -> dict:
        """Struct/Array in Felder zerlegen, jedes Einzelfeld skaliert; zu viele Felder werden ausgelassen und gemeldet."""
        known, out, skipped = self.fields.setdefault(v["id"], set()), {}, 0
        for f, fv in flatten(v["name"], raw):
            if fv is None:
                continue
            if f not in known:
                if len(known) >= MAX_FIELDS or len(f) > MAX_FIELD_NAME:
                    skipped += 1
                    if skipped > MAX_FIELDS:   # Rest gar nicht erst durchgehen
                        break
                    continue
                known.add(f)
            if _finite(fv):
                out[f] = _to_field_value(_apply_scale(fv, v))
        if skipped:
            msg = f"Zu viele oder zu lange Feldnamen (höchstens {MAX_FIELDS} Felder je Variable), Rest nicht gespeichert"
            if v["id"] in self.values:
                self.values[v["id"]]["event"] = msg
            if v["id"] not in self._fields_warned:
                self._fields_warned.add(v["id"])
                log.warning("[%s] %s: %s", self.conn["name"], v["name"], msg)
        return out

    def _cycle(self):
        """Fällige Variablen lesen und schreiben. False = in diesem Durchlauf war nichts fällig."""
        all_vars = store.list_variables(self.cid, only_enabled=True)
        read_vars = store.device_variables(all_vars)
        if not read_vars:
            self.due.clear()
            self.state.update(state="verbunden", error="Keine aktiven Variablen")
            return
        mono = time.monotonic()
        variables = due_variables(self.due, read_vars, mono)
        if not variables:
            if self._status and self._status[0]:   # der letzte Status gilt weiter, für Formeln und Bedingungen nicht veraltet
                for v in all_vars:
                    if store.is_status(v) and v["id"] in self.values:
                        self.values[v["id"]]["ts"] = time.time()
            return False
        flat_vars = [{**v["params"], "id": v["id"], "name": v["name"]} for v in variables]
        results = self._read(flat_vars)
        schedule(self.due, variables, self.conn, mono)   # erst nach erfolgreichem Lesen, sonst nach Neuverbindung sofort wieder
        ts = time.time_ns() // 1_000_000
        now = time.time()
        records = []
        errors, conn_errs, var_errs = 0, [], []
        pending = []   # (variable, wert, rohwert) gültig gelesen, Schreiben noch offen
        for v in variables:
            if v["id"] not in results:
                continue  # Plugin hat (noch) keinen neuen Wert, z. B. MQTT
            val = results[v["id"]]
            if not _finite(val):
                val = ValueError("Zahl zu groß")
            if isinstance(val, Exception):
                errors += 1
                if isinstance(val, (ConnectionError, TimeoutError, OSError)):
                    conn_errs.append(val)
                self.values[v["id"]] = {"value": None, "error": diag.redact(str(val)), "ts": now}
                var_errs.append((v, val))
                continue
            eventlog.LOG.resolved("verbindung", self.cid, v["id"])
            raw = val
            val = _apply_scale(val, v)
            entry = {"value": val if isinstance(val, (int, float, bool, str)) else str(val), "error": None, "ts": now}
            if meter.active(v.get("meter")) and isinstance(val, (int, float)) and not isinstance(val, bool):
                clean, event = meter.process(v["id"], v["meter"], val, now)
                if event:
                    entry["event"] = event
                    lvl = logging.INFO if clean is not None else logging.DEBUG
                    log.log(lvl, "[%s] %s: %s (Zähler %s)", self.conn["name"], v["name"], event, val)
                if clean is None:      # verworfen: anzeigen, aber nicht schreiben
                    entry["raw"] = val
                    self.values[v["id"]] = entry
                    continue
                if clean != val:
                    entry["raw"] = val
                val = entry["value"] = clean
            self.values[v["id"]] = entry
            self._value_hooks(v["id"], val, now)
            pending.append((v, val, raw))
        cond_cache: dict[str, tuple[bool, str | None]] = {}
        for v, val, raw in pending:
            # Bedingung erst nach dem Lesen aller Variablen prüfen, damit sie sich auf Werte desselben
            # Zyklus stützt (z. B. Druckstatus derselben Verbindung)
            cond = condition.condition_of(self.conn, v)
            if cond:
                if cond not in cond_cache:
                    cond_cache[cond] = self.cond.check(cond, self.cid, all_vars, self.values, manager.workers, now)
                ok, why = cond_cache[cond]
                if not ok:
                    self.values[v["id"]]["skipped"] = why
                    # nach der Pause den ersten Wert sofort schreiben, auch bei „nur bei Änderung“
                    self.last_written.pop(v["id"], None)
                    continue
            if not self._should_write(v, val, now):
                continue
            if isinstance(raw, (dict, list, tuple)):
                fields = self._struct_fields(v, raw)
            else:
                # Einzelwert ist schon skaliert (früher hier versehentlich ein zweites Mal)
                fields = {v["name"]: _to_field_value(val)} if val is not None else {}
            if not fields:
                continue
            records.append(self._record(v, fields, ts))
        lost = bool(conn_errs) and len(conn_errs) == len(variables)
        bad = sum(1 for v in read_vars if (self.values.get(v["id"]) or {}).get("error"))
        if not lost:   # sonst schreibt _run die Null, ab dem Beginn dieses Durchlaufs
            up = int(bad < len(read_vars))   # liefert keine einzige Variable einen Wert, ging das Lesen nicht
            with self._watch_lock:
                last = self._status
                if not up or (last and not last[0]):   # Ausfall dauert an oder ist gerade vorbei: bis hierher auffüllen
                    records += self._status_zeros(ts / 1000, ts / 1000 - (0.001 if up else 0))
                if up and not (last and last[0] and 0 <= now - last[1] < 0.9 * STATUS_MIN_S):
                    # Zeitpunkt wie die Werte dieses Durchlaufs, im SQL-Spaltenformat landen sie so in einer Zeile
                    records += self._status_records(1, [ts / 1000])
        if records:
            targets.dispatch(self.conn.get("targets") or [], records)
        self.state["cycles"] += 1
        self.state["last_read"] = now
        if lost:
            # alle Variablen mit Verbindungsfehler -> Verbindung neu aufbauen. Falsche Adressen einzelner
            # Variablen (OID/Register/Topic) sind dagegen nur eine Warnung, die Verbindung läuft weiter.
            for v in variables:
                self.due.pop(v["id"], None)   # nach dem Neuverbinden gleich wieder lesen, nicht erst nach ihrem Intervall
            raise RuntimeError(f"Alle {len(conn_errs)} Variablen fehlerhaft: {conn_errs[0]}")
        # erst hier: fallen alle aus, reicht der eine Eintrag der Verbindung
        for v, e in var_errs:
            self._problem(diag.redact(str(e) or type(e).__name__), v)
        self.state.update(state="verbunden", error=f"{bad} von {len(read_vars)} Variable(n) mit Fehler" if bad else None)
        if bad:
            first = next(x["error"] for x in (self.values.get(v["id"]) or {} for v in read_vars) if x.get("error"))
            note_error(self.hist, diag.redact(f"{self.state['error']}, z. B.: {first}"), level="warn")


# Variablen, die bis zu so viel später fällig wären, werden gleich mitgelesen (eine Abfrage statt zwei knapp hintereinander)
DUE_TOLERANCE_S = 0.05


def var_interval(conn: dict, var: dict) -> float:
    """Abfrageintervall einer Variable in s: eigenes (> 0) oder das der Verbindung."""
    own = store.var_interval(var.get("interval_s"))
    return own if own > 0 else max(0.1, float(conn.get("interval_s") or 5))


def record_interval(conn: dict, var: dict) -> float:
    """Abstand in s, in dem eine Variable normalerweise einen Wert bekommt. Der Verbindungsstatus kommt mit jedem
    Lesen, also im Takt der schnellsten Variable."""
    if not store.is_status(var):
        return var_interval(conn, var)
    own = [var_interval(conn, v) for v in store.device_variables(store.list_variables(conn["id"], only_enabled=True))]
    return max(STATUS_MIN_S, float(conn.get("interval_s") or 5), min(own, default=0))


GAP_MIN_S = 5.0   # kürzere Pausen sind bei schnellen Abfragen normal


def gap_s(conn: dict, var: dict) -> float | None:
    """Ab welchem Abstand (s) zwischen zwei gespeicherten Werten etwas fehlt. None = lässt sich nicht sagen: nur bei
    Änderung ohne Pflichtwert, mit Bedingung, oder das Gerät sendet von sich aus."""
    if store.is_status(var):
        return max(GAP_MIN_S, 3 * record_interval(conn, var))
    cls = REGISTRY.get(conn["type"])
    if condition.condition_of(conn, var) or (cls and not cls.fixed_cycle(conn.get("params") or {})):
        return None
    on_change, _, heartbeat = write_policy(conn, var)
    if on_change and heartbeat <= 0:
        return None
    return max(GAP_MIN_S, 3 * record_interval(conn, var), 2 * heartbeat if on_change else 0)


def due_variables(due: dict, variables: list[dict], mono: float) -> list[dict]:
    """Fällige Variablen. Neue (noch nicht geplante) sind sofort fällig; gelöschte fliegen aus dem Plan."""
    ids = {v["id"] for v in variables}
    for vid in [k for k in due if k not in ids]:
        del due[vid]
    return [v for v in variables if due.get(v["id"], 0.0) <= mono + DUE_TOLERANCE_S]


def schedule(due: dict, variables: list[dict], conn: dict, mono: float):
    """Nächste Abfrage im festen Raster planen; nach einer Verzögerung (langsames Gerät, Neuverbindung)
    nicht nachholen, sondern ab jetzt weiterzählen."""
    for v in variables:
        iv = var_interval(conn, v)
        prev = due.get(v["id"])
        nxt = prev + iv if prev else mono + iv
        due[v["id"]] = nxt if nxt > mono else mono + iv


def next_wait(due: dict, interval: float) -> float:
    """Wartezeit bis zur nächsten fälligen Variable, höchstens ein Verbindungsintervall
    (dann wird die Variablenliste neu gelesen)."""
    if not due:
        return interval
    return max(0.0, min(interval, min(due.values()) - time.monotonic()))


def new_hist() -> dict:
    """Leerer Verlauf für die Diagnose einer Verbindung, feste Länge."""
    return {"errors": collections.deque(maxlen=20), "read_ms": collections.deque(maxlen=60),
            "reconnects": 0, "lost": False, "connected_since": None}


def note_error(hist: dict, msg: str, level: str = "error"):
    """Fehler im Verlauf merken; gleiche Meldung hintereinander nur zählen statt wiederholen."""
    errs, now = hist["errors"], time.time()
    if errs and errs[-1]["msg"] == msg:
        errs[-1].update(last=now, count=errs[-1]["count"] + 1)
    else:
        errs.append({"ts": now, "last": now, "count": 1, "msg": msg, "level": level})


def write_policy(conn: dict, var: dict) -> tuple[bool, float, float]:
    """(nur_bei_aenderung, totzone, pflicht_schreiben_s) – Variable überschreibt Verbindung."""
    if store.is_status(var):   # wird immer geschrieben
        return False, 0.0, 0.0
    cw, vw = conn.get("write") or {}, var.get("write") or {}
    mode = vw.get("mode") if vw.get("mode") in ("immer", "aenderung") else cw.get("mode", "immer")

    def num(key, default):
        """Erste gültige Angabe: Variable vor Verbindung vor Vorgabe."""
        for src in (vw, cw):
            x = src.get(key)
            if x not in (None, ""):
                try:
                    return max(0.0, float(x))
                except (TypeError, ValueError):
                    pass
        return default
    return mode == "aenderung", num("deadband", 0.0), num("heartbeat_s", 600.0)


def changed(old, new, deadband: float) -> bool:
    """Hat sich der Wert geändert? Das Totband gilt nur für Zahlen, nicht für Bool und Text."""
    if isinstance(old, dict) or isinstance(new, dict):
        return old != new
    if isinstance(old, (int, float)) and isinstance(new, (int, float)) \
            and not isinstance(old, bool) and not isinstance(new, bool):
        return abs(new - old) > deadband if deadband > 0 else new != old
    return old != new


class Manager:
    """Verwaltet die Worker aller Verbindungen: starten, stoppen, Zustand abfragen."""

    def __init__(self):
        self.workers: dict[int, Worker] = {}
        self._last_written: dict[int, dict] = {}
        self._hist: dict[int, dict] = {}
        self.lock = threading.Lock()
        self._watch_stop: threading.Event | None = None
        self.gen = 0   # zählt bei jedem Start/Stopp hoch, damit die Oberfläche den neuen Zustand sofort sieht

    def start_all(self):
        """Beim Programmstart alle aktivierten Verbindungen starten."""
        for c in store.list_connections():
            if c["enabled"]:
                self.start(c["id"])
        if self._watch_stop is None:
            self._watch_stop = threading.Event()
            threading.Thread(target=self._watch, args=(self._watch_stop,), name="watch", daemon=True).start()

    def _watch(self, stop: threading.Event):
        """Wächter über alle Verbindungen und Datenbanken: meldet, was hängt. Eigener Thread, weil der betroffene gerade
        auf die Gegenstelle wartet."""
        while not stop.wait(WATCH_S):
            for w in [*list(self.workers.values()), *list(targets.workers.values())]:
                try:
                    w.watch()
                except Exception as e:  # noqa: BLE001 - der Wächter darf nie enden
                    log.exception("Wächter: %s", e)

    def start(self, cid):
        """Verbindung (neu) starten, mit den aktuell gespeicherten Einstellungen."""
        with self.lock:
            self._stop_locked(cid)
            conn = store.get_connection(cid)
            if not conn or conn["type"] not in REGISTRY:
                return
            w = Worker(conn)
            # "Nur bei Änderung" über Neustarts (z. B. Variable bearbeitet) hinweg beibehalten
            w.last_written = self._last_written.setdefault(cid, {})
            w.hist = self._hist.setdefault(cid, new_hist())
            self.workers[cid] = w
            self.gen += 1
            w.start()

    def _stop_locked(self, cid):
        """Worker herausnehmen und beenden; der Aufrufer hält die Sperre."""
        w = self.workers.pop(cid, None)
        if w:
            self.gen += 1
            w.stop()
            eventlog.LOG.end_source("verbindung", cid)

    def stop(self, cid):
        with self.lock:
            self._stop_locked(cid)

    def restart_if_running(self, cid):
        """Nach Änderungen an der Verbindung oder ihren Variablen neu starten. Eine gestoppte bleibt
        gestoppt."""
        if cid in self.workers:
            self.start(cid)

    def reload_symbols(self, cid) -> bool:
        """Symboltabelle einer laufenden Verbindung neu laden lassen (beim nächsten Lesezyklus).
        False: Verbindung läuft nicht oder ist gerade nicht verbunden (beim Verbinden wird ohnehin neu geladen)."""
        w = self.workers.get(cid)
        plugin = w.plugin if w else None
        if plugin is None or not plugin.supports_reload:
            return False
        plugin.request_reload()
        return True

    def stop_all(self):
        """Beim Programmende alles stoppen und Zustände sichern, die sonst verloren wären."""
        if self._watch_stop is not None:
            self._watch_stop.set()
            self._watch_stop = None
        with self.lock:
            stopped = list(self.workers.values())
            for cid in list(self.workers):
                self._stop_locked(cid)
        meter.flush()
        # Worker-Threads werden nicht abgewartet: Zustände (z. B. Formel-integral) hier sofort sichern
        for w in stopped:
            flush = getattr(w.plugin, "flush", None)
            if flush:
                try:
                    flush()
                except Exception as e:
                    log.warning("[%s] Zustand nicht gesichert: %s", w.conn.get("name"), e)

    def status(self):
        """Zustand und aktuelle Werte aller Verbindungen, auch der gestoppten."""
        out = {}
        for c in store.list_connections():
            w = self.workers.get(c["id"])
            out[c["id"]] = {"running": w is not None, **(w.state if w else {"state": "gestoppt"}),
                            # Kopie: der Lese-Thread legt währenddessen neue Einträge an
                            "values": {str(k): v for k, v in (dict(w.values) if w else {}).items()}}
        return out


    def diagnostics(self) -> list[dict]:
        """Je Verbindung: Zustand, Lesedauer (letzte/Ø/max), Neuverbindungen, Fehlerverlauf."""
        out = []
        for c in store.list_connections():
            w = self.workers.get(c["id"])
            h = w.hist if w else self._hist.get(c["id"]) or new_hist()
            st = w.state if w else {"state": "gestoppt"}
            ms = list(h["read_ms"])
            nvars = [v for v in store.list_variables(c["id"]) if v["enabled"]]
            vals = dict(w.values) if w else {}
            out.append({
                "id": c["id"], "name": c["name"], "type": c["type"], "running": w is not None,
                "state": st.get("state"), "error": st.get("error"), "interval_s": c.get("interval_s"),
                "cycles": st.get("cycles", 0), "last_read": st.get("last_read"),
                "read_ms": st.get("read_ms"), "read_ms_avg": round(sum(ms) / len(ms), 1) if ms else None,
                "read_ms_max": max(ms) if ms else None,
                "connected_since": h["connected_since"], "reconnects": h["reconnects"],
                "vars": len(nvars), "vars_err": sum(1 for v in nvars if (vals.get(v["id"]) or {}).get("error")),
                "errors": [dict(e) for e in list(h["errors"])],
            })
        return out


manager = Manager()


def test_connection(conn: dict, variables: list[dict]) -> dict:
    """Einmal verbinden und alle (aktiven) Variablen lesen, ohne zu schreiben."""
    cls = REGISTRY[conn["type"]]
    plugin = cls(conn["params"])
    t0 = time.monotonic()
    plugin.connect()
    try:
        info = plugin.info()
        values = read_once(plugin, variables)
        return {"ok": True, "ms": round((time.monotonic() - t0) * 1000), "info": info, "values": values}
    finally:
        plugin.disconnect()


def read_once(plugin, variables: list[dict]) -> dict:
    """Aktive Variablen einmal lesen (ohne Schreiben). Rückgabe {vid: {"value"} oder {"error"}}."""
    variables = store.device_variables(variables)
    flat = [{**v["params"], "id": v["id"], "name": v["name"]} for v in variables if v["enabled"]]
    res = plugin.read(flat) if flat else {}
    warmup = getattr(plugin, "warmup_s", 0)
    if flat and warmup:
        time.sleep(warmup)  # z. B. MQTT: auf erste (retained) Nachrichten warten
        res = plugin.read(flat)
    byid = {v["id"]: v for v in variables}
    values = {str(k): ({"error": diag.redact(str(v))} if isinstance(v, Exception) else
                       {"error": "Zahl zu groß"} if not _finite(v) else
                       {"value": _apply_scale(v, byid[k]) if not isinstance(v, (dict, list)) else v})
              for k, v in res.items() if k in byid}
    missing = {str(v["id"]): {"error": "noch kein Wert empfangen"} for v in variables
               if v["enabled"] and str(v["id"]) not in values}
    return {**values, **missing}


_check_locks: dict = {}
_check_locks_guard = threading.Lock()


def check_variables(conn: dict, params_list: list[dict]) -> dict[int, str] | None:
    """Adressen neuer Variablen mit einer eigenen, kurzen Verbindung prüfen (None = Typ kann nicht prüfen).

    Je Verbindung nur eine Prüfung gleichzeitig (jede öffnet eine eigene Sitzung zum Gerät, z. B. S7 mit
    begrenzten Verbindungsressourcen); läuft schon eine, kommt ConnectionError."""
    from .plugins.base import ConnectionPlugin
    cls = REGISTRY[conn["type"]]
    if cls.check_variables is ConnectionPlugin.check_variables:
        return None
    with _check_locks_guard:
        lock = _check_locks.setdefault(conn.get("id"), threading.Lock())
    if not lock.acquire(blocking=False):
        raise ConnectionError("Adressprüfung für diese Verbindung läuft bereits")
    try:
        plugin = cls(conn["params"])
        plugin.connect()
        try:
            return plugin.check_variables(params_list)
        finally:
            plugin.disconnect()
    finally:
        lock.release()


def browse_connection(conn: dict) -> list[dict]:
    """Variablen der Gegenstelle auflisten. Nutzt eine eigene Verbindung, damit die laufende Aufzeichnung
    nicht gestört wird."""
    cls = REGISTRY[conn["type"]]
    plugin = cls(conn["params"])
    plugin.connect()
    try:
        return units.fill(plugin.browse())
    finally:
        plugin.disconnect()
