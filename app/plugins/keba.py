"""KEBA KeContact P20/P30 über das UDP-Protokoll (Port 7090).

Die Wallbox schickt ihre Antworten immer an UDP-Port 7090 des Absenders, deshalb
muss der Collector lokal auf Port 7090 lauschen. Mehrere KEBA-Verbindungen teilen
sich einen Socket; Antworten werden über die Absender-IP zugeordnet.
"""
from __future__ import annotations

import json
import socket
import threading
import time

from .base import ConnectionPlugin, Field, timeout_s

PORT = 7090
# Feld: (Bericht, Beschreibung, Faktor)
FIELDS = {
    "State": (2, "Ladezustand (0 Start, 1 nicht bereit, 2 bereit, 3 lädt, 4 Fehler, 5 unterbrochen)", 1),
    "Plug": (2, "Stecker (7 = Fahrzeug gesteckt und verriegelt)", 1),
    "Error1": (2, "Fehlercode 1", 1),
    "Error2": (2, "Fehlercode 2", 1),
    "Enable sys": (2, "Laden freigegeben", 1),
    "Max curr": (2, "Aktueller Strom-Sollwert [A]", 0.001),
    "Curr user": (2, "Strom-Sollwert Benutzer [A]", 0.001),
    "Curr HW": (2, "Max. Strom Hardware [A]", 0.001),
    "Setenergy": (2, "Energievorgabe [kWh]", 0.0001),
    "Input": (2, "Eingang X1", 1),
    "Output": (2, "Ausgang X2", 1),
    "U1": (3, "Spannung L1 [V]", 1), "U2": (3, "Spannung L2 [V]", 1), "U3": (3, "Spannung L3 [V]", 1),
    "I1": (3, "Strom L1 [A]", 0.001), "I2": (3, "Strom L2 [A]", 0.001), "I3": (3, "Strom L3 [A]", 0.001),
    "P": (3, "Ladeleistung [W]", 0.001),
    "PF": (3, "Leistungsfaktor [%]", 0.1),
    "E pres": (3, "Energie aktuelle Ladung [kWh]", 0.0001),
    "E total": (3, "Energie gesamt [kWh]", 0.0001),
}

_SOCK = {"sock": None, "refs": 0, "lock": threading.Lock()}
_GLOBAL = threading.Lock()


class KebaUdpPlugin(ConnectionPlugin):
    """KEBA-Wallbox über UDP. Die Wallbox antwortet immer an Port 7090, deshalb teilen sich alle
    KEBA-Verbindungen einen Socket."""

    type_id = "keba"
    transport = "udp"
    default_port = 7090
    label = "KEBA Wallbox (UDP)"
    description = ("KEBA KeContact P20/P30 c- und x-Serie über die UDP-Schnittstelle. Bei der c-Serie muss im "
                   "Gerät DIP-Schalter DSW1.3 auf ON stehen. P30 x-Serie und P40 alternativ über Modbus TCP "
                   "(Vorlage). Nicht gleichzeitig mit Modbus TCP verwenden.")
    supports_browse = True
    connection_fields = [
        Field("host", "IP-Adresse", required=True),
        Field("timeout", "Timeout (s)", "number", 2),
    ]
    variable_fields = [
        Field("field", "Wert", "select", "P", options=list(FIELDS),
              help="P = Ladeleistung, E pres = Energie aktuelle Ladung, E total = Zählerstand, State = Ladezustand"),
    ]

    def connect(self):
        """Gemeinsamen Socket beim ersten Benutzer öffnen und mitzählen, wer ihn verwendet."""
        with _GLOBAL:
            if _SOCK["sock"] is None:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                # Kein SO_REUSEADDR: Damit könnte ein anderes Programm denselben Port öffnen und die Antworten abfangen
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):   # Windows erlaubt das sonst auch ohne die Option
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                try:
                    s.bind(("0.0.0.0", PORT))
                except OSError as e:
                    s.close()
                    raise ConnectionError(
                        f"UDP-Port {PORT} ist belegt ({e}). Läuft evcc oder eine andere KEBA-Software auf diesem "
                        "Rechner? Dann die Werte über die evcc-Verbindung lesen.")
                _SOCK["sock"] = s
            _SOCK["refs"] += 1
        self._joined = True
        self.ip = socket.gethostbyname(self.params["host"].strip())
        self._report(2)

    def disconnect(self):
        """Abmelden; der letzte Benutzer schließt den Socket. _joined verhindert doppeltes Abziehen."""
        if not getattr(self, "_joined", False):
            return
        self._joined = False
        with _GLOBAL:
            _SOCK["refs"] -= 1
            if _SOCK["refs"] <= 0 and _SOCK["sock"] is not None:
                _SOCK["sock"].close()
                _SOCK["sock"] = None
                _SOCK["refs"] = 0

    def _report(self, n: int) -> dict:
        """Bericht n anfordern und auf die passende Antwort warten. Die Sperre hält Antworten verschiedener
        Wallboxen auseinander."""
        timeout = timeout_s(self.params, 2)
        with _SOCK["lock"]:
            s = _SOCK["sock"]
            if s is None:
                raise ConnectionError("UDP-Socket geschlossen")
            s.settimeout(0)
            try:  # alte Antworten verwerfen
                while True:
                    s.recvfrom(4096)
            except (BlockingIOError, OSError):
                pass
            s.sendto(f"report {n}".encode(), (self.ip, PORT))
            deadline = time.monotonic() + timeout
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError(f"Keine Antwort von KEBA {self.ip} (UDP aktiviert? DIP-Schalter DSW1.3)")
                s.settimeout(left)
                try:
                    data, addr = s.recvfrom(4096)
                except socket.timeout:
                    continue
                if addr[0] != self.ip:
                    continue
                try:
                    doc = json.loads(data.decode("utf-8", "replace"))
                except (ValueError, RecursionError):
                    continue
                if isinstance(doc, dict) and str(doc.get("ID")) == str(n):
                    time.sleep(0.1)  # KEBA: mind. 100 ms zwischen Befehlen
                    return doc

    def read(self, variables):
        """Nur die Berichte abrufen, aus denen Werte gebraucht werden, jeden einmal."""
        reports, out = {}, {}
        for v in variables:
            f = v.get("field") or "P"
            try:
                if f not in FIELDS:
                    raise ValueError(f"Unbekannter Wert {f}")
                n = FIELDS[f][0]
                if n not in reports:
                    reports[n] = self._report(n)
                if f not in reports[n]:
                    raise KeyError(f"{f} nicht in Bericht {n}")
                out[v["id"]] = float(reports[n][f]) * FIELDS[f][2]
            except (TimeoutError, ConnectionError):
                raise
            except Exception as e:
                out[v["id"]] = e
        return out

    def browse(self):
        r = {2: self._report(2), 3: self._report(3)}
        items = []
        for f, (n, label, scale) in FIELDS.items():
            if f in r[n]:
                items.append({"name": f.lower().replace(" ", "_"), "label": f"{f}: {label}",
                              "info": str(round(float(r[n][f]) * scale, 4)), "params": {"field": f}})
        return items
