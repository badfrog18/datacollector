"""MQTT-Abonnent (Bibliothek: paho-mqtt).

Abonniert die Topics der Variablen und merkt sich die letzte Nachricht.
Pro Abfragezyklus wird der letzte Wert geschrieben (oder nur neue Nachrichten,
je nach Einstellung). JSON-Nutzdaten lassen sich per Pfad auswerten, z. B.
ENERGY.Power oder sensors[0].value.
"""
from __future__ import annotations

import collections
import json
import logging
import re
import threading
import time
import uuid

from .base import ConnectionPlugin, Field, safe_path

log = logging.getLogger(__name__)

# Grenzen je Verbindung, damit ein Broker mit sehr vielen oder großen Nachrichten nicht den Speicher füllt
# Suchen: Einträge insgesamt, Zeichen je Pfad, Ebenen je Nachricht (die Nachrichten kommen von beliebigen Teilnehmern)
MAX_ITEMS, MAX_PATH, MAX_LEVELS = 20_000, 500, 50
MAX_MSG = 4 * 1048576       # größere Nachrichten werden nicht ausgewertet
MAX_BYTES = 64 * 1048576    # alle gemerkten Nachrichten zusammen
MAX_TOPICS = 50_000

_PATH_RE = re.compile(r"[^.\[\]]+|\[\d+\]")


def json_path(obj, path: str):
    """Wert per Pfad aus JSON holen, z. B. ENERGY.Power oder sensors[0].value.

    Schlüssel dürfen selbst Punkte enthalten (OBIS-Kennzahlen wie "1.8.0" beim
    AMIS-Leser oder SML-Leseköpfen): pro Ebene wird zuerst der längste passende
    Schlüssel gesucht, z. B. "1.8.0" vor "1".
    """
    if not path:
        return obj
    toks = _PATH_RE.findall(path)
    i = 0
    while i < len(toks):
        tok = toks[i]
        if tok.startswith("["):
            obj = obj[int(tok[1:-1])]
            i += 1
            continue
        if isinstance(obj, dict):
            end = i + 1
            while end < len(toks) and not toks[end].startswith("["):
                end += 1
            for j in range(end, i, -1):        # längster Schlüssel zuerst
                key = ".".join(toks[i:j])
                if key in obj:
                    obj = obj[key]
                    i = j
                    break
            else:
                raise KeyError(tok)
        else:
            obj = obj[tok]
            i += 1
    return obj


def parse_payload(raw: bytes, path: str, dtype: str):
    """Nachricht in einen Wert wandeln, bei JSON über den Pfad."""
    text = raw.decode("utf-8", "replace").strip()
    val = text
    try:
        val = json.loads(text)
    except ValueError:
        pass
    if path:
        if not isinstance(val, (dict, list)):
            raise ValueError("Nachricht ist kein JSON, JSON-Pfad nicht anwendbar")
        val = json_path(val, path)
    return convert(val, dtype)


def convert(val, dtype):
    """Text oder JSON-Wert in den gewünschten Datentyp wandeln. „auto“ erkennt Zahlen und übliche
    Schaltwörter wie on/ein."""
    dtype = (dtype or "auto").lower()
    if isinstance(val, str):
        low = val.lower()
        if dtype in ("auto", "bool") and low in ("on", "true", "ein", "an", "open", "off", "false", "aus", "closed"):
            return low in ("on", "true", "ein", "an", "open")
        if dtype in ("auto", "zahl"):
            try:
                return float(val) if any(c in val for c in ".eE") else int(val)
            except ValueError:
                if dtype == "zahl":
                    raise ValueError(f"Keine Zahl: {val!r}")
    if dtype == "zahl":
        return float(val)
    if dtype == "bool":
        return bool(val)
    if dtype == "text":
        return val if isinstance(val, str) else json.dumps(val)
    return val


def _cost(topic: str, payload) -> int:
    """Ungefährer Speicherbedarf eines Eintrags; der feste Anteil steht für Python-Objekte und Verwaltung."""
    return len(topic) + 300 + (len(payload) if isinstance(payload, (bytes, bytearray)) else 0)


def topic_matches(sub: str, topic: str) -> bool:
    """Passt das Topic zum Abonnement mit den Platzhaltern + und #?"""
    s, t = sub.split("/"), topic.split("/")
    for i, part in enumerate(s):
        if part == "#":
            return True
        if i >= len(t) or (part != "+" and part != t[i]):
            return False
    return len(s) == len(t)


class MqttPlugin(ConnectionPlugin):
    """MQTT-Abonnent. Der Broker schickt Nachrichten, wann er will; read() liefert die jeweils letzte je
    Topic."""

    type_id = "mqtt"
    label = "MQTT"
    description = ("Abonniert Topics eines MQTT-Brokers (z. B. Mosquitto, Tasmota, Shelly, Zigbee2MQTT). "
                   "Werte als Zahl/Text oder aus JSON per Pfad.")
    supports_browse = True
    warmup_s = 2.0
    connection_fields = [
        Field("host", "Broker-Adresse", required=True),
        Field("port", "Port", "number", 1883),
        Field("username", "Benutzer"),
        Field("password", "Passwort", "password"),
        Field("tls", "TLS", "select", "aus", options=["aus", "an"], help="Meist Port 8883"),
        Field("tls_ca", "CA-Zertifikat (Datei)", help="Nur bei eigener CA/selbstsigniertem Broker: PEM-Datei im Datenordner"),
        Field("client_id", "Client-ID", help="Leer = automatisch"),
        Field("qos", "QoS", "select", "0", options=["0", "1"]),
        Field("mode", "MQTT-Werte schreiben", "select", "jeder Zyklus",
              options=["jeder Zyklus", "nur neue Nachrichten"],
              help="'jeder Zyklus': letzter Wert in jedem Abfrageintervall. "
                   "'nur neue Nachrichten': nur wenn seit dem letzten Zyklus etwas kam."),
        Field("browse_topic", "Suchen: Topic-Filter", default="#", help="z. B. tele/# oder shellies/#"),
    ]
    variable_fields = [
        Field("topic", "Topic", required=True, help="z. B. tele/pv/SENSOR. Wildcards + und # erlaubt (letzte Nachricht zählt)."),
        Field("json_path", "JSON-Pfad", help="z. B. ENERGY.Power oder data[0].temp. Leer = ganze Nachricht."),
        Field("datatype", "Datentyp", "select", "auto", options=["auto", "zahl", "bool", "text"]),
        Field("max_age_s", "Max. Alter (s)", "number", help="Ältere Werte nicht schreiben. Leer = egal."),
    ]

    def __init__(self, params):
        super().__init__(params)
        self.client = None
        self.lock = threading.Lock()
        # topic -> (zeit, payload), älteste zuerst; statt payload die Länge, wenn die Nachricht zu groß war
        self.last: collections.OrderedDict[str, tuple[float, bytes | int]] = collections.OrderedDict()
        self._bytes = 0            # Summe aus _cost() über self.last
        self._limit_warned = False
        self.subscribed: set[str] = set()
        self.seen_ts: dict[int, float] = {}
        self.connected = threading.Event()
        self.conn_error = None

    # ---------- Verbindung ----------
    def _make_client(self):
        import paho.mqtt.client as mqtt
        p = self.params
        cid = p.get("client_id") or f"datacollector-{uuid.uuid4().hex[:8]}"
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid)
        if p.get("username"):
            c.username_pw_set(p["username"], p.get("password") or None)
        if p.get("tls") == "an":
            c.tls_set(ca_certs=safe_path(p["tls_ca"]) if p.get("tls_ca") else None)
        c.on_connect = self._on_connect
        c.on_disconnect = self._on_disconnect
        c.on_message = self._on_message
        c.reconnect_delay_set(1, 30)
        return c

    def connect(self):
        """Verbinden und warten, bis der Broker angenommen hat. Danach verbindet paho bei Abbrüchen selbst
        neu."""
        p = self.params
        self.client = self._make_client()
        self.client.connect(p["host"], int(p.get("port") or 1883), keepalive=30)
        self.client.loop_start()
        if not self.connected.wait(10):
            err = self.conn_error or "keine Antwort vom Broker"
            self.disconnect()
            raise ConnectionError(f"MQTT: {err}")

    def disconnect(self):
        if self.client is not None:
            try:
                self.client.loop_stop()
                self.client.disconnect()
            except Exception:
                pass
            self.client = None
        self.connected.clear()

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        """Nach jedem Verbinden neu abonnieren, der Broker merkt sich Abonnements nicht immer."""
        if reason_code.is_failure:
            self.conn_error = f"Broker lehnt ab: {reason_code}"
            return
        self.conn_error = None
        qos = int(self.params.get("qos") or 0)
        with self.lock:
            for t in self.subscribed:
                client.subscribe(t, qos)
        self.connected.set()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties=None):
        self.connected.clear()
        self.conn_error = f"Verbindung getrennt: {reason_code}"

    def _on_message(self, client, userdata, msg):
        payload = msg.payload if len(msg.payload) <= MAX_MSG else len(msg.payload)
        with self.lock:
            old = self.last.pop(msg.topic, None)
            if old:
                self._bytes -= _cost(msg.topic, old[1])
            self.last[msg.topic] = (time.time(), payload)
            self._bytes += _cost(msg.topic, payload)
            if self._bytes > MAX_BYTES or len(self.last) > MAX_TOPICS:
                self._evict()

    def _evict(self):
        """Älteste Nachrichten vergessen, bis die Grenzen eingehalten sind. Direkt abonnierte Topics bleiben, weil
        ihre Variable sonst den Wert verlöre; bei Platzhaltern (+, #) zählt ohnehin nur die neueste Nachricht.
        Aufrufer hält self.lock."""
        for _ in range(len(self.last)):
            if self._bytes <= MAX_BYTES and len(self.last) <= MAX_TOPICS:
                break
            topic = next(iter(self.last))
            if topic in self.subscribed:
                self.last.move_to_end(topic)   # beim nächsten Mal nicht wieder als Erstes prüfen
                continue
            self._bytes -= _cost(topic, self.last.pop(topic)[1])
        if not self._limit_warned:
            self._limit_warned = True
            log.warning("MQTT %s: mehr als %d Topics oder %d MB im Speicher, älteste Nachrichten werden verworfen. "
                        "Topic-Filter enger wählen.", self.params.get("host"), MAX_TOPICS, MAX_BYTES // 1048576)

    def _ensure_subscribed(self, topics):
        qos = int(self.params.get("qos") or 0)
        with self.lock:
            new = [t for t in topics if t not in self.subscribed]
            self.subscribed.update(new)
        for t in new:
            self.client.subscribe(t, qos)

    # ---------- Lesen ----------
    @classmethod
    def fixed_cycle(cls, params):
        return params.get("mode") != "nur neue Nachrichten"

    def read(self, variables):
        if not self.connected.is_set():
            # paho verbindet selbst neu; kurz warten, sonst Fehler melden
            if not self.connected.wait(5):
                raise ConnectionError(self.conn_error or "MQTT nicht verbunden")
        self._ensure_subscribed({v["topic"].strip() for v in variables if v.get("topic")})
        only_new = self.params.get("mode") == "nur neue Nachrichten"
        now = time.time()
        with self.lock:
            last = dict(self.last)
        out = {}
        for v in variables:
            sub = (v.get("topic") or "").strip()
            if not sub:
                out[v["id"]] = ValueError("Topic fehlt")
                continue
            if "+" in sub or "#" in sub:
                hits = [(ts, p) for t, (ts, p) in last.items() if topic_matches(sub, t)]
                entry = max(hits, key=lambda x: x[0]) if hits else None
            else:
                entry = last.get(sub)
            if entry is None:
                continue  # noch keine Nachricht -> nichts schreiben
            ts, payload = entry
            if v.get("max_age_s") not in (None, "") and now - ts > float(v["max_age_s"]):
                continue
            if only_new and self.seen_ts.get(v["id"]) == ts:
                continue
            self.seen_ts[v["id"]] = ts
            if isinstance(payload, int):
                out[v["id"]] = ValueError(f"Nachricht zu groß ({payload} Byte, höchstens {MAX_MSG})")
                continue
            try:
                out[v["id"]] = parse_payload(payload, (v.get("json_path") or "").strip(), v.get("datatype"))
            except Exception as e:
                out[v["id"]] = ValueError(f"{type(e).__name__}: {e}")
        return out

    # ---------- Suchen ----------
    def browse(self):
        flt = (self.params.get("browse_topic") or "#").strip()
        self._ensure_subscribed([flt])
        time.sleep(5)
        with self.lock:
            last = {t: p for t, (_, p) in self.last.items() if isinstance(p, bytes) and topic_matches(flt, t)}
        items = []
        for topic in sorted(last):
            payload = last[topic]
            text = payload.decode("utf-8", "replace").strip()
            try:
                obj = json.loads(text)
            except (ValueError, RecursionError):   # RecursionError: sehr tief verschachtelt
                obj = None
            if len(items) >= MAX_ITEMS:
                break
            if isinstance(obj, (dict, list)):
                for path, val in _leaves(obj):
                    if len(items) >= MAX_ITEMS:
                        break
                    if (isinstance(val, (int, float, bool)) or isinstance(val, str)) and len(path) <= MAX_PATH:
                        items.append({"name": f"{topic}.{path}".replace("/", "_"),
                                      "label": f"{topic}  →  {path}", "info": str(val)[:40],
                                      "params": {"topic": topic, "json_path": path, "datatype": "auto"}})
            else:
                items.append({"name": topic.replace("/", "_"), "label": topic, "info": text[:40],
                              "params": {"topic": topic, "json_path": "", "datatype": "auto"}})
        return items


def _leaves(obj, prefix="", depth=0):
    """Einzelwerte eines JSON-Dokuments mit ihrem Pfad, höchstens MAX_LEVELS Ebenen tief."""
    if isinstance(obj, (dict, list)) and depth >= MAX_LEVELS:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _leaves(v, f"{prefix}.{k}" if prefix else str(k), depth + 1)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _leaves(v, f"{prefix}[{i}]", depth + 1)
    else:
        yield prefix, obj
