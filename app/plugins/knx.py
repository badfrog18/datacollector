"""KNX über KNXnet/IP (Bibliothek: xknx, MIT).

Verbindet sich mit einer KNX-IP-Schnittstelle (Tunneling) oder einem IP-Router (Routing/Multicast),
hört alle Gruppentelegramme mit und merkt sich je Gruppenadresse den letzten Wert. Optional werden
Leseanfragen (GroupValueRead) gesendet: beim Start und/oder in jedem Abfragezyklus.
Es wird nichts auf den Bus geschrieben außer diesen Leseanfragen.
"""
from __future__ import annotations

import asyncio
import enum
import logging
import re
import threading
import time

from .base import ConnectionPlugin, Field, safe_path

log = logging.getLogger(__name__)

MODES = ["Tunneling (UDP)", "Tunneling (TCP)", "Routing (Multicast)", "Automatisch (Schnittstelle suchen)"]
SECURE = ["aus", "KNX IP Secure (Keyring-Datei)"]
NAT = ["automatisch", "an", "aus"]
READ_MODES = ["nur beim Start", "jeder Zyklus", "nie (nur mithören)"]
DPTS = [
    "auto", "1.001 Schalten (Ein/Aus)", "1.002 Bool", "1.009 Offen/Geschlossen", "1.019 Fenster/Tür",
    "5.001 Prozent (0-100 %)", "5.003 Winkel (°)", "5.004 Prozent (0-255)", "5.010 Zähler (0-255)",
    "6.010 Zähler (-128..127)", "7.001 Impulse (16 bit)", "7.012 Strom (mA)", "8.001 Impulse (±16 bit)",
    "9.001 Temperatur (°C)", "9.002 Temperaturdifferenz (K)", "9.004 Helligkeit (Lux)", "9.005 Windgeschwindigkeit (m/s)",
    "9.006 Luftdruck (Pa)", "9.007 Luftfeuchte (%)", "9.008 Luftqualität (ppm)", "9.020 Spannung (mV)",
    "9.021 Strom (mA)", "9.024 Leistung (kW)", "9.025 Volumenstrom (l/h)", "12.001 Zähler (32 bit)",
    "13.001 Zähler (±32 bit)", "13.010 Wirkenergie (Wh)", "13.013 Wirkenergie (kWh)", "14.019 Strom (A)",
    "14.027 Spannung (V)", "14.033 Frequenz (Hz)", "14.056 Leistung (W)", "14.068 Temperatur (°C, 4 Byte)",
    "14.076 Volumen (m³)", "16.000 Text (ASCII)", "16.001 Text (Latin-1)", "17.001 Szenennummer",
    "20.102 Heizbetriebsart", "232.600 RGB-Farbe",
]
_GA = re.compile(r"^\d{1,2}/\d{1,2}/\d{1,3}$|^\d{1,2}/\d{1,4}$|^\d{1,5}$")


def _behind_nat() -> bool:
    """Docker im Bridge-Netz: die Schnittstelle sieht nur die Unraid-IP. Dann muss sie an die Absender-Adresse
    antworten (Route Back / NAT-Modus), sonst schickt sie die Antwort an die interne Container-IP."""
    import os
    return os.environ.get("DC_RUNTIME") == "docker" or os.path.exists("/.dockerenv")


def explain(err: str) -> str:
    """Häufige Fehlertexte von xknx in einen Hinweis übersetzen, was zu tun ist."""
    e = err.lower()
    if "no usable knx/ip device" in e:
        return ("Keine KNX-Schnittstelle gefunden. Die automatische Suche per Multicast funktioniert im Docker-Bridge-Netz "
                "nicht: IP-Adresse der Schnittstelle eintragen (Verbindungsart Tunneling UDP).")
    if "tunnel connection could not be established" in e or "connectionerror" in e and "timeout" in e:
        return ("Die Schnittstelle antwortet nicht oder lehnt ab. IP/Port prüfen (Standard 3671), Ping testen; "
                "sind alle Tunnel belegt (ETS, Visualisierung, Home Assistant)? Ältere Schnittstellen haben nur 1 Tunnel. "
                "Bei 'Tunneling (TCP)' auf 'Tunneling (UDP)' wechseln.")
    if "no_more_connections" in e or "no more connections" in e:
        return "Alle Tunnel der Schnittstelle sind belegt (ETS, Visualisierung, Home Assistant …). Einen Tunnel freigeben."
    return err


def dpt_unit(opt: str) -> str:
    """Einheit zum DPT-Eintrag der Auswahlliste, z. B. „9.001 Temperatur (°C)“ -> °C."""
    from .. import units
    if not opt or opt == "auto":
        return ""
    return {"5.001": "%", "5.003": "°", "14.068": "°C"}.get(opt.split()[0]) or units.from_label(opt)


def _ga_ok(ga: str) -> bool:
    """Sieht der Text wie eine Gruppenadresse aus?"""
    return bool(_GA.match(ga or ""))


def _dpt_id(text: str) -> str:
    """Nummer aus der Auswahl („9.001 Temperatur“ wird zu „9.001“)."""
    return (text or "auto").split()[0]


def guess_dpt(payload) -> str:
    """Grobe Vermutung aus der Telegrammlänge (für 'auto' und die Suche)."""
    from xknx.dpt import DPTBinary
    if isinstance(payload, DPTBinary):
        return "1.001"
    n = len(payload.value)
    return {1: "5.010", 2: "9.001", 4: "14.056", 14: "16.001"}.get(n, "")


def to_value(v):
    """Aufzählungen und Sondertypen von xknx in Zahl oder Text wandeln."""
    if isinstance(v, (bool, int, float, str)) or v is None:
        return v
    if isinstance(v, enum.Enum):
        return v.value if isinstance(v.value, (int, float, str)) else v.name
    return str(v)


def decode(payload, dpt: str):
    """Telegramminhalt mit dem DPT dekodieren; bei „auto“ wird er aus der Länge geschätzt."""
    from xknx.dpt import DPTArray, DPTBase, DPTBinary
    d = dpt if dpt and dpt != "auto" else guess_dpt(payload)
    if not d:
        if isinstance(payload, DPTArray):
            return int.from_bytes(bytes(payload.value), "big")
        return payload.value
    tr = DPTBase.parse_transcoder(d)
    if tr is None:
        raise ValueError(f"Unbekannter DPT {d}")
    if isinstance(payload, DPTBinary) and getattr(tr, "payload_type", None) is DPTArray:
        raise ValueError(f"DPT {d} erwartet mehr als 1 Bit")
    return to_value(tr.from_knx(payload))


class KnxPlugin(ConnectionPlugin):
    """KNX-Anbindung. Werte kommen als Telegramme vom Bus, read() liefert die zuletzt empfangenen. xknx
    arbeitet mit asyncio und läuft deshalb in einem eigenen Thread."""

    type_id = "knx"
    label = "KNX (KNXnet/IP)"
    description = ("KNX über eine IP-Schnittstelle (Tunneling) oder einen IP-Router (Routing). Liest Gruppenadressen "
                   "mit Datenpunkttyp (DPT) durch Mithören und optionale Leseanfragen; schreibt nichts auf den Bus.")
    supports_browse = True
    warmup_s = 2.0
    connection_fields = [
        Field("mode", "Verbindungsart", "select", MODES[0], options=MODES,
              help="Tunneling (UDP): KNX-IP-Schnittstellen wie MDT SCN-IP000, Weinzierl, Gira (empfohlen). TCP nur bei neueren "
                   "Geräten/KNX Secure. Routing: KNX-IP-Router per Multicast (Docker: Netzwerk 'host' nötig)."),
        Field("host", "Schnittstelle / Router (IP)", help="IP der KNX-IP-Schnittstelle. Leer nur bei Routing oder automatischer Suche (Suche geht nicht im Docker-Bridge-Netz)."),
        Field("port", "Port", "number", 3671),
        Field("local_ip", "Eigene IP (optional)", help="Nur bei mehreren Netzwerkkarten bzw. für Routing"),
        Field("nat", "NAT / Route Back", "select", NAT[0], options=NAT,
              help="Automatisch: an, wenn der Collector im Docker-Bridge-Netz läuft (z. B. Unraid). Die Schnittstelle "
                   "antwortet dann an die Absender-Adresse. Nur bei Tunneling UDP relevant."),
        Field("individual_address", "Physikalische Adresse (optional)", help="z. B. 1.1.250 (Routing). Tunneling: leer = von der Schnittstelle"),
        Field("secure", "KNX IP Secure", "select", SECURE[0], options=SECURE,
              help="Keyring-Datei (.knxkeys) aus der ETS exportieren und in den Datenordner legen"),
        Field("knxkeys_file", "Keyring-Datei", help="z. B. /data/haus.knxkeys"),
        Field("knxkeys_password", "Keyring-Passwort", "password"),
        Field("read_mode", "Leseanfragen senden", "select", READ_MODES[0], options=READ_MODES,
              help="Nur Gruppenadressen mit gesetztem Lese-Flag antworten. 'jeder Zyklus' belastet den Bus: Intervall nicht zu kurz wählen."),
        Field("values", "KNX-Werte schreiben", "select", "jeder Zyklus", options=["jeder Zyklus", "nur neue Telegramme"],
              help="'jeder Zyklus': letzter Wert in jedem Intervall. 'nur neue Telegramme': nur wenn seitdem ein Telegramm kam."),
        Field("browse_s", "Suchen: Mithören (s)", "number", 20, help="So lange werden Telegramme gesammelt"),
    ]
    variable_fields = [
        Field("ga", "Gruppenadresse", required=True, help="z. B. 1/2/3 (3-stufig), 1/234 (2-stufig) oder 2563"),
        Field("dpt", "Datenpunkttyp (DPT)", "select", "auto", options=DPTS,
              help="Wie in der ETS. 'auto' rät aus der Länge (2 Byte = 9.xxx, 4 Byte = 14.xxx) – besser genau angeben."),
        Field("max_age_s", "Max. Alter (s)", "number", help="Ältere Werte nicht schreiben. Leer = egal."),
    ]

    def __init__(self, params):
        super().__init__(params)
        self.lock = threading.Lock()
        self.last: dict[str, tuple[float, object]] = {}     # GA -> (zeit, payload)
        self.seen_ts: dict[int, float] = {}
        self.requested: set[str] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.thread: threading.Thread | None = None
        self.xknx = None
        self.connected = threading.Event()
        self.error: str | None = None

    # ---------- Verbindung ----------
    def _config(self):
        from xknx.io import ConnectionConfig, ConnectionType, SecureConfig
        p = self.params
        mode = p.get("mode") or MODES[0]
        secure = p.get("secure") == SECURE[1]
        sc = None
        if secure:
            if not p.get("knxkeys_file"):
                raise ValueError("KNX IP Secure: Keyring-Datei angeben")
            sc = SecureConfig(knxkeys_file_path=safe_path(p["knxkeys_file"]),
                              knxkeys_password=p.get("knxkeys_password") or "")
        if mode.startswith("Tunneling (UDP)"):
            ct = ConnectionType.TUNNELING
        elif mode.startswith("Tunneling (TCP)"):
            ct = ConnectionType.TUNNELING_TCP_SECURE if secure else ConnectionType.TUNNELING_TCP
        elif mode.startswith("Routing"):
            ct = ConnectionType.ROUTING_SECURE if secure else ConnectionType.ROUTING
        elif (p.get("host") or "").strip():
            # 'Automatisch' mit eingetragener IP: direkt Tunneling zu dieser Schnittstelle (Suche per Multicast
            # klappt im Docker-Bridge-Netz nicht und ist hier unnötig)
            ct = ConnectionType.TUNNELING_TCP_SECURE if secure else ConnectionType.TUNNELING
        else:
            ct = ConnectionType.AUTOMATIC
        if ct in (ConnectionType.TUNNELING, ConnectionType.TUNNELING_TCP, ConnectionType.TUNNELING_TCP_SECURE) \
                and not (p.get("host") or "").strip():
            raise ValueError("IP-Adresse der KNX-Schnittstelle fehlt")
        if secure and ct == ConnectionType.TUNNELING:
            raise ValueError("KNX IP Secure geht nur mit 'Tunneling (TCP)' oder 'Routing'")
        nat = p.get("nat") or NAT[0]
        route_back = nat == NAT[1] or (nat == NAT[0] and _behind_nat())
        kw = dict(connection_type=ct, gateway_port=int(p.get("port") or 3671), auto_reconnect=True,
                  auto_reconnect_wait=5, secure_config=sc, route_back=route_back)
        if (p.get("host") or "").strip():
            kw["gateway_ip"] = p["host"].strip()
        if (p.get("local_ip") or "").strip():
            kw["local_ip"] = p["local_ip"].strip()
        if (p.get("individual_address") or "").strip():
            kw["individual_address"] = p["individual_address"].strip()
        return ConnectionConfig(**kw)

    def endpoint(self):
        mode = self.params.get("mode") or MODES[0]
        if mode not in MODES[:2] or not str(self.params.get("host") or "").strip():
            return None  # Routing (Multicast) bzw. Suche: kein einzelnes Ziel
        ep = super().endpoint()
        if ep:
            ep["transport"] = "udp" if mode == MODES[0] else "tcp"
        return ep

    def connect(self):
        """Thread starten und warten, bis die Schnittstelle verbunden ist oder ablehnt."""
        cfg = self._config()
        self.error = None
        self.connected.clear()
        ready = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(cfg, ready), name="knx", daemon=True)
        self.thread.start()
        if not ready.wait(20) or not self.connected.is_set():
            err = self.error or "keine Antwort von der KNX-Schnittstelle"
            self.disconnect()
            raise ConnectionError(f"KNX: {explain(err)}")

    def _run(self, cfg, ready):
        """Thread der Ereignisschleife. ready kommt auch bei einem Fehler, damit connect() nicht bis zur
        Zeitgrenze wartet."""
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._start(cfg))
            ready.set()
            self.loop.run_forever()
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            ready.set()
        finally:
            try:
                if self.xknx is not None:
                    self.loop.run_until_complete(self.xknx.stop())
            except Exception:
                pass
            self.loop.close()

    async def _start(self, cfg):
        """xknx aufbauen. rate_limit schont den Bus: höchstens 20 Telegramme pro Sekunde."""
        from xknx import XKNX
        from xknx.core import XknxConnectionState
        self.xknx = XKNX(connection_config=cfg, telegram_received_cb=self._on_telegram,
                         connection_state_changed_cb=self._on_state, rate_limit=20)
        await self.xknx.start()
        if self.xknx.connection_manager.state == XknxConnectionState.CONNECTED:
            self.connected.set()

    def _on_state(self, state):
        """Verbindungswechsel von xknx merken; read() meldet die Störung."""
        from xknx.core import XknxConnectionState
        if state == XknxConnectionState.CONNECTED:
            self.connected.set()
            self.error = None
        else:
            self.connected.clear()
            self.error = f"Verbindung: {state.value}"

    def _on_telegram(self, telegram):
        """Wert zu einer Gruppenadresse merken. Leseanfragen enthalten keinen Wert und werden übergangen."""
        from xknx.telegram import GroupAddress
        from xknx.telegram.apci import GroupValueResponse, GroupValueWrite
        if not isinstance(telegram.destination_address, GroupAddress):
            return
        if not isinstance(telegram.payload, (GroupValueWrite, GroupValueResponse)):
            return
        ga = str(telegram.destination_address)
        with self.lock:
            self.last[ga] = (time.time(), telegram.payload.value)

    def disconnect(self):
        loop = self.loop
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(loop.stop)
        if self.thread is not None:
            self.thread.join(10)
        self.thread = None
        self.loop = None
        self.xknx = None
        self.connected.clear()

    def _send_reads(self, gas):
        """Aktuelle Werte auf dem Bus anfragen, weil viele Geräte nur bei Änderung senden."""
        from xknx.telegram import GroupAddress, Telegram
        from xknx.telegram.apci import GroupValueRead
        if not self.xknx or not self.loop:
            return
        for ga in gas:
            t = Telegram(destination_address=GroupAddress(ga), payload=GroupValueRead())
            self.loop.call_soon_threadsafe(self.xknx.telegrams.put_nowait, t)

    @staticmethod
    def _norm(ga: str) -> str:
        """Einheitliche Schreibweise der Gruppenadresse, wie xknx sie liefert."""
        from xknx.telegram import GroupAddress
        return str(GroupAddress(ga.strip()))

    # ---------- Lesen ----------
    @classmethod
    def fixed_cycle(cls, params):
        return params.get("values") != "nur neue Telegramme"

    def read(self, variables):
        if not self.connected.is_set():
            if not self.connected.wait(5):
                raise ConnectionError(self.error or "KNX nicht verbunden")
        out, gas = {}, {}
        for v in variables:
            raw = (v.get("ga") or "").strip()
            if not _ga_ok(raw):
                out[v["id"]] = ValueError(f"Ungültige Gruppenadresse: {raw!r}")
                continue
            try:
                gas[v["id"]] = self._norm(raw)
            except Exception as e:
                out[v["id"]] = ValueError(f"Gruppenadresse: {e}")
        mode = self.params.get("read_mode") or READ_MODES[0]
        if mode == "jeder Zyklus":
            self._send_reads(sorted(set(gas.values())))
        elif mode == "nur beim Start":
            new = sorted(set(gas.values()) - self.requested)
            self.requested.update(new)
            self._send_reads(new)
        only_new = self.params.get("values") == "nur neue Telegramme"
        now = time.time()
        with self.lock:
            last = dict(self.last)
        for v in variables:
            ga = gas.get(v["id"])
            if ga is None or ga not in last:
                continue    # noch kein Telegramm -> nichts schreiben
            ts, payload = last[ga]
            if v.get("max_age_s") not in (None, "") and now - ts > float(v["max_age_s"]):
                continue
            if only_new and self.seen_ts.get(v["id"]) == ts:
                continue
            self.seen_ts[v["id"]] = ts
            try:
                out[v["id"]] = decode(payload, _dpt_id(v.get("dpt")))
            except Exception as e:
                out[v["id"]] = ValueError(f"DPT {_dpt_id(v.get('dpt'))}: {type(e).__name__}: {e}")
        return out

    # ---------- Suchen ----------
    def browse(self):
        wait = max(3.0, min(float(self.params.get("browse_s") or 20), 120.0))
        time.sleep(wait)
        with self.lock:
            last = dict(self.last)
        items = []

        def key(ga):
            return [int(x) for x in ga.split("/")]
        for ga in sorted(last, key=key):
            _, payload = last[ga]
            d = guess_dpt(payload)
            try:
                val = decode(payload, d)
            except Exception:
                val = payload.value if hasattr(payload, "value") else payload
            dpt_opt = next((o for o in DPTS if o.split()[0] == d), "auto")
            items.append({"name": "ga_" + ga.replace("/", "_"), "label": ga,
                          "info": f"{val} (vermutlich DPT {d or '?'}; bitte prüfen)",
                          "params": {"ga": ga, "dpt": dpt_opt}, "unit": dpt_unit(dpt_opt)})
        return items


def ets_items(entries: list[dict]) -> list[dict]:
    """Einträge aus dem ETS-Import -> Suchergebnis-Format der Oberfläche."""
    def dpt_option(d):
        """Passender Eintrag der DPT-Auswahl: genau gleich, sonst dieselbe Hauptgruppe, sonst „auto“."""
        if not d:
            return "auto"
        exact = next((o for o in DPTS if o.split()[0] == d), None)
        if exact:
            return exact
        main = d.split(".")[0] + "."
        return next((o for o in DPTS if o.startswith(main)), "auto")
    items, seen = [], {}
    for e in entries:
        nm = e.get("name") or e["ga"]
        seen[nm] = seen.get(nm, 0) + 1
        if seen[nm] > 1:          # gleicher Name mehrfach -> Gruppenadresse anhängen
            nm = f"{nm} {e['ga'].replace('/', '-')}"
        opt = dpt_option(e.get("dpt"))
        info = f"DPT {e['dpt']}" if e.get("dpt") else "ohne DPT"
        if opt == "auto" and e.get("dpt"):
            info += " (nicht in der Liste, bitte prüfen)"
        if e.get("desc"):
            info += " · " + e["desc"][:60]
        items.append({"group": " › ".join(e.get("path") or []) or "Ohne Gruppe",
                      "name": nm, "label": f"{e['ga']}  {e.get('name') or ''}".strip(),
                      "info": info, "params": {"ga": e["ga"], "dpt": opt}, "unit": dpt_unit(opt)})
    return items
