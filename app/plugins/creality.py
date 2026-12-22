"""Creality-3D-Drucker mit Creality OS (K1-, K2-Serie, Hi, Ender-3 V3) über die lokale WebSocket-Schnittstelle.

Die Drucker liefern auf ws://<IP>:9999 ohne Root und ohne Anmeldung ihren Zustand als JSON. Das ist dieselbe
Schnittstelle, die Creality Print und die Weboberfläche des Druckers nutzen. Sie ist nicht offiziell
dokumentiert; die Schlüssel stammen aus Mitschnitten der Community (K1C, K1 Max, K2 Plus, K2 Pro).

Ablauf:
* Nach dem Verbindungsaufbau schickt der Drucker laufend Telegramme, meist nur die geänderten Felder
  (Delta). Ein Hintergrund-Thread führt sie zu einem Gesamtzustand zusammen.
* Schickt der Drucker {"ModeCode": "heart_beat"}, antworten wir mit dem Text "ok".
* Kommt länger nichts, fragen wir mit {"method": "get", "params": {"ReqPrinterPara": 1}} den vollen
  Zustand ab. Bleibt der Drucker trotzdem stumm, meldet read() einen Fehler und der Collector verbindet neu.

Das Plugin sendet nur Abfragen ("get") und nie "set": es kann den Drucker nicht steuern.
"""
from __future__ import annotations

import json
import logging
import math
import posixpath
import re
import threading
import time

from .base import ConnectionPlugin, Field
from .mqtt import convert, json_path

log = logging.getLogger(__name__)

SUBPROTOCOL = "wsslicer"          # wie die Weboberfläche des Druckers
MAX_MSG = 1024 * 1024             # Dateilisten werden nicht abgefragt, Telegramme sind wenige KB groß
# Grenzen für den Gesamtzustand: der Drucker (oder wer an seiner Adresse antwortet) darf den Speicher nicht füllen
MAX_KEYS = 500                    # ein K2 Pro liefert rund 150 Schlüssel
MAX_KEY_LEN = 100
MAX_TEXT = 2048                   # längere Texte werden gekürzt
MAX_NESTED = 8 * 1024             # Strukturen (err, …) höchstens so groß (als JSON)
_HOST_RE = re.compile(r"^\[?[A-Za-z0-9._:%-]+\]?$")
PROBE_S = 10.0                    # nach so viel Stille den vollen Zustand anfragen
REQ_FULL = {"method": "get", "params": {"ReqPrinterPara": 1}}
DTYPES = ["auto", "zahl", "bool", "text"]

#: Abgeleitete Werte, die der Drucker so nicht liefert
STATUS = "status"                 # Text: idle, printing, paused, completed, stopped, error …
FILE = "fileName"                 # printFileName ohne Pfad

#: Schlüssel: (Bezeichnung, Einheit, Gruppe). Reihenfolge = Reihenfolge beim Suchen.
FIELDS: dict[str, tuple[str, str, str]] = {
    STATUS: ("Druckstatus (Text: idle, printing, paused, completed, stopped, error)", "", "Druck"),
    "state": ("Druckstatus-Code (0 bereit, 1 druckt, 2 fertig, 4 abgebrochen, 5 pausiert)", "", "Druck"),
    "deviceState": ("Gerätezustand-Code (0 frei, 1 beschäftigt, 7 referenziert)", "", "Druck"),
    "printProgress": ("Fortschritt", "%", "Druck"),
    "printLeftTime": ("Restzeit", "s", "Druck"),
    "printJobTime": ("Bisherige Druckdauer", "s", "Druck"),
    FILE: ("Dateiname", "", "Druck"),
    "printFileName": ("Dateiname mit Pfad", "", "Druck"),
    "layer": ("Aktuelle Schicht", "", "Druck"),
    "TotalLayer": ("Schichten gesamt", "", "Druck"),
    "usedMaterialLength": ("Verbrauchtes Filament", "mm", "Druck"),
    "realTimeSpeed": ("Geschwindigkeit", "mm/s", "Druck"),
    "realTimeFlow": ("Volumenstrom", "mm³/s", "Druck"),
    "curFeedratePct": ("Geschwindigkeitsfaktor", "%", "Druck"),
    "curFlowratePct": ("Flussfaktor", "%", "Druck"),
    "nozzleTemp": ("Düse Ist", "°C", "Temperaturen"),
    "targetNozzleTemp": ("Düse Soll", "°C", "Temperaturen"),
    "bedTemp0": ("Bett Ist", "°C", "Temperaturen"),
    "targetBedTemp0": ("Bett Soll", "°C", "Temperaturen"),
    "boxTemp": ("Kammer Ist (nur Modelle mit Kammersensor, z. B. K2 Pro/Plus, K1 Max)", "°C", "Temperaturen"),
    "targetBoxTemp": ("Kammer Soll (nur Modelle mit Kammerheizung)", "°C", "Temperaturen"),
    "modelFanPct": ("Bauteillüfter", "%", "Lüfter"),
    "caseFanPct": ("Gehäuselüfter", "%", "Lüfter"),
    "auxiliaryFanPct": ("Zusatzlüfter (Seitenlüfter)", "%", "Lüfter"),
    "lightSw": ("Licht (1 an)", "", "Sonstiges"),
    "cfsConnect": ("CFS angeschlossen (1 ja)", "", "Sonstiges"),
    "err.errcode": ("Fehlercode (0 = kein Fehler)", "", "Fehler"),
    "err.key": ("Fehlerschlüssel", "", "Fehler"),
}

#: Werte, die beim Suchen nicht zusätzlich als „weitere Felder“ angeboten werden (Positionen, Texte ohne Messwert)
_SKIP_EXTRA = {"curPosition", "autohome", "hostname", "model", "modelVersion", "err", "webrtcSupport"}


def _finite(text: str):
    """Kommazahl aus dem JSON; Überlauf (1e999) wird zu None statt inf."""
    val = float(text)
    return val if math.isfinite(val) else None


def _clean(val):
    """Wert für den Gesamtzustand begrenzen. Liefert (übernehmen, Wert)."""
    if isinstance(val, str):
        return True, val[:MAX_TEXT]
    if isinstance(val, (dict, list)):
        try:
            if len(json.dumps(val, separators=(",", ":"))) > MAX_NESTED:
                return False, None
        except (TypeError, ValueError, RecursionError):
            return False, None
    return True, val


def derive_status(state: dict) -> str | None:
    """Druckstatus als Text aus state/err; None, solange noch kein Zustand bekannt ist."""
    err = state.get("err")
    if isinstance(err, dict):
        try:
            if int(float(err.get("errcode") or 0)) != 0:
                return "error"
        except (TypeError, ValueError):
            pass
    code = state.get("state")
    if code in (None, ""):
        return None
    try:
        code = int(float(code))
    except (TypeError, ValueError):
        return "unknown"
    return {0: "idle", 1: "printing", 2: "completed", 4: "stopped", 5: "paused"}.get(code, f"state_{code}")


def value_of(state: dict, key: str):
    """Wert eines Schlüssels aus dem Gesamtzustand (inkl. abgeleiteter Werte). KeyError, wenn nicht vorhanden."""
    if key == STATUS:
        val = derive_status(state)
        if val is None:
            raise KeyError(key)
        return val
    if key == FILE:
        path = state.get("printFileName")
        if path is None:
            raise KeyError(key)
        return posixpath.basename(str(path))
    if key in state:            # Schlüssel mit Punkt zuerst wörtlich
        return state[key]
    return json_path(state, key)


class CrealityPlugin(ConnectionPlugin):
    """Creality-Drucker. Er schickt Änderungen von selbst: Ein Empfangs-Thread hält den letzten Stand, read()
    liest nur daraus."""

    type_id = "creality"
    label = "Creality 3D-Drucker (K1/K2)"
    description = ("Creality-Drucker mit Creality OS (K2 Pro, K2 Plus, K2, K1, K1C, K1 Max, Hi, Ender-3 V3) über die "
                   "lokale WebSocket-Schnittstelle (Port 9999, ohne Root). Temperaturen samt Soll, Druckstatus, "
                   "Fortschritt, Restzeit, Datei, Lüfter, Fehler. Nur lesen.")
    supports_browse = True
    default_port = 9999
    connection_fields = [
        Field("host", "IP-Adresse", required=True, help="IP des Druckers (Einstellungen → Netzwerk am Display)"),
        Field("port", "Port", "number", 9999),
        Field("timeout", "Timeout (s)", "number", 5, help="Verbindungsaufbau und Warten auf die ersten Daten"),
        Field("stale_s", "Daten veraltet nach (s)", "number", 30,
              help="Kommt so lange nichts vom Drucker, gilt die Verbindung als gestört und wird neu aufgebaut. "
                   "Mindestens 15."),
    ]
    variable_fields = [
        Field("field", "Wert", required=True, default="nozzleTemp",
              help="Schlüssel aus dem Datenstrom, z. B. nozzleTemp, targetNozzleTemp, bedTemp0, boxTemp, "
                   "printProgress, printLeftTime, status, fileName, modelFanPct, err.errcode. "
                   "„Suchen“ listet alle Werte, die der Drucker liefert."),
        Field("datatype", "Datentyp", "select", "auto", options=DTYPES),
    ]

    def __init__(self, params):
        super().__init__(params)
        self.ws = None
        self.thread = None
        self.lock = threading.Lock()
        self.state: dict = {}
        self.last_rx = 0.0
        self.error: str | None = None
        self._stop = threading.Event()
        self._first = threading.Event()
        self._full_logged = False

    # ------------------------------------------------------------ Einstellungen
    @property
    def timeout(self) -> float:
        try:
            return min(max(float(self.params.get("timeout") or 5), 1.0), 60.0)
        except (TypeError, ValueError):
            return 5.0

    @property
    def stale_s(self) -> float:
        """So lange darf der Drucker schweigen, bevor die Verbindung als gestört gilt (15 s bis 1 h)."""
        try:
            return min(max(float(self.params.get("stale_s") or 30), 15.0), 3600.0)
        except (TypeError, ValueError):
            return 30.0

    def _url(self) -> str:
        """WebSocket-Adresse aus der Eingabe. Nur Adresse oder Hostname sind erlaubt, damit nichts anderes in
        die URL gelangt."""
        host = str(self.params.get("host") or "").strip()
        if not host:
            raise ValueError("IP-Adresse fehlt")
        if "://" in host:
            host = host.split("://", 1)[1]
        host = host.split("/", 1)[0]
        if not _HOST_RE.match(host):
            raise ValueError("Ungültige IP-Adresse (nur Adresse oder Hostname, ohne Benutzer, Pfad oder Leerzeichen)")
        try:
            port = int(float(self.params.get("port") or 9999))
        except (TypeError, ValueError):
            port = 9999
        if not 1 <= port <= 65535:
            raise ValueError(f"Ungültiger Port {port}")
        if ":" in host and not host.startswith("["):
            if host.count(":") == 1:          # host:port im IP-Feld
                host, p = host.split(":")
                port = int(p) if p.isdigit() else port
            else:                             # IPv6
                host = f"[{host}]"
        return f"ws://{host}:{port}/"

    # ------------------------------------------------------------ Verbindung
    def connect(self):
        from websockets.sync.client import connect as ws_connect
        url = self._url()
        try:
            ws = ws_connect(url, open_timeout=self.timeout, close_timeout=2, max_size=MAX_MSG,
                            subprotocols=[SUBPROTOCOL], ping_interval=None,
                            proxy=None)   # Gerät im LAN: immer direkt, nie über HTTP(S)_PROXY der Umgebung
            # wie „with connect(...)“, aber über connect()/disconnect() verteilt (websockets ≥ 17 warnt sonst)
            self.ws = ws.__enter__()
        except Exception as e:
            raise ConnectionError(f"Drucker nicht erreichbar ({url}): {type(e).__name__}: {e}") from None
        self._stop.clear()
        self._first.clear()
        self.error = None
        self.last_rx = time.monotonic()
        self.thread = threading.Thread(target=self._loop, name=f"creality-{self.params.get('host')}", daemon=True)
        self.thread.start()
        self._send(REQ_FULL)
        if not self._first.wait(self.timeout):
            err = self.error
            self.disconnect()
            raise ConnectionError("Drucker antwortet nicht mit Daten" + (f" ({err})" if err else "")
                                  + " – ist es ein Creality-Drucker mit Creality OS?")

    def disconnect(self):
        self._stop.set()
        ws, self.ws = self.ws, None
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        t, self.thread = self.thread, None
        if t is not None and t is not threading.current_thread():
            t.join(3)

    def _send(self, obj) -> None:
        ws = self.ws
        if ws is None:
            return
        try:
            ws.send(obj if isinstance(obj, str) else json.dumps(obj, separators=(",", ":")))
        except Exception as e:  # Abbruch erkennt der Empfangs-Thread
            log.debug("Creality: Senden fehlgeschlagen: %s", e)

    def _loop(self):
        """Empfangs-Thread. Kommt länger nichts, fragt er den vollen Stand ab, um eine tote Verbindung zu
        erkennen."""
        from websockets.exceptions import ConnectionClosed
        last_probe = time.monotonic()
        while not self._stop.is_set():
            ws = self.ws
            if ws is None:
                break
            try:
                raw = ws.recv(timeout=1.0)
            except TimeoutError:
                now = time.monotonic()
                if now - self.last_rx > PROBE_S and now - last_probe > PROBE_S:
                    last_probe = now
                    self._send(REQ_FULL)
                continue
            except ConnectionClosed as e:
                self.error = f"Verbindung vom Drucker getrennt ({e.rcvd.code if e.rcvd else 'ohne Code'})"
                break
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"
                break
            self._handle(raw)
        if not self._stop.is_set():
            log.info("Creality %s: %s", self.params.get("host"), self.error or "Empfang beendet")

    def _handle(self, raw) -> None:
        """Nachricht in den Stand übernehmen; auf Herzschläge antworten, sonst trennt der Drucker."""
        if isinstance(raw, (bytes, bytearray)):
            raw = raw.decode("utf-8", "replace")
        self.last_rx = time.monotonic()
        if raw == "ok":
            return
        try:
            # NaN/Infinity und Überlauf nicht als Messwert übernehmen
            msg = json.loads(raw, parse_constant=lambda _c: None, parse_float=_finite)
        except (TypeError, ValueError, RecursionError):   # RecursionError: böswillig tief verschachtelt
            return
        if not isinstance(msg, dict):
            return
        if msg.get("ModeCode") == "heart_beat":
            self._send("ok")
            return
        # Einmalige Antworten (Dateilisten, Objektlisten …) nicht in den Zustand übernehmen
        msg = {k: v for k, v in msg.items() if not (k.startswith("ret") or k in ("objects", "probedMatrix"))}
        if not msg:
            return
        dropped = 0
        with self.lock:
            for key, val in msg.items():
                ok, val = _clean(val)
                if not ok or len(key) > MAX_KEY_LEN or (key not in self.state and len(self.state) >= MAX_KEYS):
                    dropped += 1
                    continue
                self.state[key] = val
        if dropped and not self._full_logged:
            self._full_logged = True
            log.warning("Creality %s: %d Feld(er) verworfen (zu groß oder mehr als %d Schlüssel) – "
                        "antwortet dort wirklich ein Drucker?", self.params.get("host"), dropped, MAX_KEYS)
        self._first.set()

    def info(self) -> dict:
        with self.lock:
            s = dict(self.state)
        out = {k: s[k] for k in ("model", "modelVersion", "hostname") if s.get(k) not in (None, "")}
        return {k: str(v)[:100] for k, v in out.items()}

    def _snapshot(self) -> dict:
        """Kopie des Stands, oder ConnectionError wenn er veraltet ist. So werden keine alten Werte
        weitergeschrieben."""
        alive = self.thread is not None and self.thread.is_alive() and self.ws is not None
        silent = time.monotonic() - self.last_rx
        if not alive:
            raise ConnectionError(f"Creality: {self.error or 'nicht verbunden'}")
        if silent > self.stale_s:
            raise ConnectionError(f"Creality: seit {int(silent)} s keine Daten vom Drucker")
        with self.lock:
            return dict(self.state)

    # ------------------------------------------------------------ Lesen
    def read(self, variables):
        state = self._snapshot()
        out = {}
        for v in variables:
            key = str(v.get("field") or "").strip()
            if not key:
                out[v["id"]] = ValueError("Wert (Schlüssel) fehlt")
                continue
            try:
                val = value_of(state, key)
            except (KeyError, IndexError, TypeError):
                continue  # liefert dieser Drucker (noch) nicht -> nichts schreiben
            if val is None or isinstance(val, (dict, list)):
                if isinstance(val, (dict, list)):
                    out[v["id"]] = ValueError(f"{key} ist eine Struktur – bitte Unterfeld angeben, z. B. {key}.…")
                continue
            try:
                out[v["id"]] = convert(val, v.get("datatype"))
            except Exception as e:
                out[v["id"]] = ValueError(f"{type(e).__name__}: {e}")
        return out

    # ------------------------------------------------------------ Suchen
    def browse(self):
        state = self._snapshot()
        items = []
        for key, (label, unit, group) in FIELDS.items():
            try:
                val = value_of(state, key)
            except (KeyError, IndexError, TypeError):
                continue
            if isinstance(val, (dict, list)):
                continue
            it = {"name": key.replace(".", "_"), "label": f"{key}: {label}", "info": str(val)[:40],
                  "params": {"field": key, "datatype": "text" if key in (STATUS, FILE, "printFileName", "err.key")
                             else "auto"},
                  "group": group}
            if unit:
                it["unit"] = unit
            items.append(it)
        known = set(FIELDS) | _SKIP_EXTRA
        for key in sorted(state, key=str.lower):
            val = state[key]
            if key in known or isinstance(val, (dict, list)) or val is None:
                continue
            if isinstance(val, str) and len(val) >= 60:
                continue
            items.append({"name": key, "label": key, "info": str(val)[:40],
                          "params": {"field": key, "datatype": "auto"}, "group": "Weitere Felder"})
        return items
