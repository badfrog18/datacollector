"""BACnet/IP (Bibliothek: BACpypes3, MIT).

Liest Eigenschaften (Standard: Present_Value) von BACnet-Objekten eines Geräts, z. B. aus der
Gebäudeleittechnik (Heizung, Lüftung, Klima, Zähler). Mehrere Werte gehen gebündelt per
ReadPropertyMultiple; kann das Gerät das nicht, wird automatisch einzeln gelesen (ReadProperty).
Geräte hinter einem BACnet-Router (z. B. MS/TP) werden über Netz und MAC-Adresse erreicht.
Es wird nichts geschrieben.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import re
import threading

from .base import ConnectionPlugin, Field

log = logging.getLogger(__name__)

MAX_BROWSE = 3000
#: Objekttypen mit Messwert-Charakter, die "Variablen suchen" anbietet
BROWSE_TYPES = (
    "analog-input", "analog-output", "analog-value", "binary-input", "binary-output", "binary-value",
    "multi-state-input", "multi-state-output", "multi-state-value", "accumulator", "pulse-converter",
    "large-analog-value", "integer-value", "positive-integer-value", "characterstring-value", "loop",
)
ABBR = {
    "ai": "analog-input", "ao": "analog-output", "av": "analog-value",
    "bi": "binary-input", "bo": "binary-output", "bv": "binary-value",
    "mi": "multi-state-input", "msi": "multi-state-input", "mo": "multi-state-output", "mso": "multi-state-output",
    "mv": "multi-state-value", "msv": "multi-state-value", "acc": "accumulator", "pc": "pulse-converter",
    "lav": "large-analog-value", "iv": "integer-value", "piv": "positive-integer-value",
    "csv": "characterstring-value", "lo": "loop", "dev": "device",
}
_OBJ = re.compile(r"^\s*([A-Za-z][A-Za-z-]*|\d+)\s*[,:\s]?\s*(\d+)\s*$")
_NETMAC = re.compile(r"^\s*(\d{1,5})\s*:\s*(\d+|0x[0-9A-Fa-f]+)\s*$")
#: häufige Einheiten (EngineeringUnits) als Kurzzeichen für die Suche
UNITS = {
    "degrees-celsius": "°C", "degrees-fahrenheit": "°F", "degrees-kelvin": "K", "delta-degrees-kelvin": "K",
    "percent": "%", "percent-relative-humidity": "% rF", "watts": "W", "kilowatts": "kW", "megawatts": "MW",
    "watt-hours": "Wh", "kilowatt-hours": "kWh", "megawatt-hours": "MWh", "volts": "V", "millivolts": "mV",
    "kilovolts": "kV", "amperes": "A", "milliamperes": "mA", "hertz": "Hz", "pascals": "Pa", "kilopascals": "kPa",
    "hectopascals": "hPa", "bars": "bar", "millibars": "mbar", "cubic-meters": "m³", "cubic-meters-per-hour": "m³/h",
    "liters": "l", "liters-per-hour": "l/h", "liters-per-minute": "l/min", "liters-per-second": "l/s",
    "parts-per-million": "ppm", "luxes": "lx", "seconds": "s", "minutes": "min", "hours": "h",
    "meters-per-second": "m/s", "revolutions-per-minute": "1/min", "volt-amperes": "VA",
    "kilovolt-amperes": "kVA", "volt-amperes-reactive": "var", "kilovolt-amperes-reactive": "kvar",
    "power-factor": "cos φ", "kilojoules": "kJ", "megajoules": "MJ", "kilograms": "kg",
}


def parse_object(text: str) -> str:
    """'AI1', 'ai:1', 'analog-input,1', '0,1' -> 'analog-input,1' (Schreibweise von BACpypes3)."""
    text = str(text or "")
    m = _OBJ.match(text) if len(text) <= 80 else None   # lange Leerzeichenfolgen kosten im Muster quadratisch Zeit
    if not m:
        raise ValueError(f"Objekt {text[:80]!r} nicht erkannt, z. B. analog-input,1 oder AI1")
    typ, inst = m.group(1), int(m.group(2))
    if inst > 4194303:
        raise ValueError(f"Objekt-Instanz {inst} zu groß (max. 4194303)")
    if typ.isdigit():
        from bacpypes3.basetypes import ObjectType
        try:
            typ = str(ObjectType(int(typ)))
        except Exception:
            raise ValueError(f"Objekttyp {typ} unbekannt")
    else:
        typ = ABBR.get(typ.lower(), typ.lower())
        from bacpypes3.basetypes import ObjectType
        try:
            ObjectType(typ)
        except Exception:
            raise ValueError(f"Objekttyp {typ!r} unbekannt, z. B. analog-input, binary-value, AI, BV")
    return f"{typ},{inst}"


def device_address(params: dict) -> str:
    """Zieladresse in BACpypes3-Schreibweise: 'ip:port' bzw. 'netz:mac@ip:port' (Gerät hinter BACnet-Router)."""
    host = str(params.get("host") or "").strip()
    if not host:
        raise ValueError("IP-Adresse fehlt")
    if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", host):
        import socket
        try:
            host = socket.gethostbyname(host)
        except OSError as e:
            raise ConnectionError(f"Name {host!r} nicht auflösbar: {e}") from e
    try:
        port = int(float(params.get("port") or 47808))
    except (TypeError, ValueError):
        raise ValueError("Port ungültig")
    if not 0 < port < 65536:
        raise ValueError("Port ungültig")
    route = str(params.get("route") or "").strip()
    if not route:
        return f"{host}:{port}"
    m = _NETMAC.match(route)
    if not m:
        raise ValueError(f"Netz:MAC {route!r} nicht erkannt, z. B. 2001:5")
    return f"{int(m.group(1))}:{m.group(2)}@{host}:{port}"


def to_python(val):
    """BACpypes3-Werte in einfache Python-Werte umwandeln."""
    from bacpypes3 import primitivedata as pd
    if isinstance(val, pd.Null) or val is None:
        raise ValueError("Kein Wert (Null)")
    if isinstance(val, pd.Boolean):
        return bool(val)
    if isinstance(val, pd.Enumerated):
        return int(val)            # z. B. Binary_PV inactive/active -> 0/1
    if isinstance(val, (pd.Real, pd.Double)):
        return float(val)
    if isinstance(val, (pd.Unsigned, pd.Integer)):
        return int(val)
    if isinstance(val, pd.CharacterString):
        return str(val)
    if isinstance(val, pd.BitString):
        return sum(1 << i for i, b in enumerate(val) if b)   # Bit 0 = erstes Bit (z. B. Status_Flags in-alarm)
    if isinstance(val, pd.ObjectIdentifier):
        return f"{val[0]},{val[1]}"
    if isinstance(val, (list, tuple)):
        return [to_python(v) for v in val]
    if isinstance(val, (int, float, str, bool)):
        return val
    return str(val)


def _err_text(e: BaseException) -> str:
    """Fehler-, Reject- und Abort-Antworten verständlich machen."""
    code = None
    for attr in ("errorCode", "reason"):
        try:
            code = getattr(e, attr, None)
        except Exception:
            code = None
        if code is not None:
            break
    txt = str(code) if code is not None else (str(e) or type(e).__name__)
    if "unknown-object" in txt:
        return "Objekt im Gerät nicht vorhanden (unknown-object)"
    if "unknown-property" in txt:
        return "Eigenschaft beim Objekt nicht vorhanden (unknown-property)"
    if "read-access-denied" in txt:
        return "Lesen verweigert (read-access-denied)"
    return f"BACnet: {txt}"


class _Fail(Exception):
    """Fehlerantwort des Geräts auf eine Anfrage, die Verbindung selbst ist in Ordnung."""

    pass


class BacnetPlugin(ConnectionPlugin):
    """BACnet/IP-Gerät. BACpypes3 arbeitet mit asyncio, deshalb läuft es in einem eigenen Thread mit eigener
    Ereignisschleife; read() wartet dort auf das Ergebnis."""

    type_id = "bacnet"
    transport = "udp"
    default_port = 47808
    label = "BACnet/IP"
    description = ("BACnet/IP für Gebäudeleittechnik (Heizung, Lüftung, Klima, Zähler). Liest Present_Value oder "
                   "andere Eigenschaften von Objekten wie analog-input,1; Variablen suchen liest die Objektliste "
                   "des Geräts. Geräte hinter einem BACnet-Router (MS/TP) über Netz:MAC.")
    supports_browse = True
    connection_fields = [
        Field("host", "IP-Adresse", required=True,
              help="IP des BACnet-Geräts bzw. des BACnet-Routers. Funktioniert auch im Docker-Bridge-Netz (Unicast)."),
        Field("port", "Port", "number", 47808, help="Standard 47808 (0xBAC0)"),
        Field("route", "Netz:MAC hinter Router (optional)",
              help="Nur für Geräte hinter einem BACnet-Router, z. B. MS/TP-Gerät 5 im Netz 2001: 2001:5"),
        Field("device_id", "Geräte-Instanz (optional)",
              help="Device-ID des Geräts. Leer = per Who-Is an die IP-Adresse ermitteln."),
        Field("rpm", "Werte je Anfrage", "number", 20,
              help="Mehrere Werte gebündelt lesen (ReadPropertyMultiple). 1 = einzeln. Kann das Gerät das nicht, "
                   "wird automatisch einzeln gelesen."),
        Field("timeout", "Timeout (s)", "number", 3),
        Field("local_port", "Eigener UDP-Port", "number", 0,
              help="0 = automatisch (empfohlen, mehrere Verbindungen möglich). 47808 nur, wenn das Gerät "
                   "Antworten fest an Port 47808 schickt; dann nur eine BACnet-Verbindung je Collector."),
        Field("local_ip", "Eigene IP (optional)",
              help="Nur bei mehreren Netzwerkkarten, z. B. 192.168.178.60/24. Leer = automatisch."),
        Field("local_id", "Eigene Geräte-Instanz", "number", 4194302,
              help="Device-ID des Collectors im BACnet-Netz. Muss im Netz eindeutig sein."),
    ]
    variable_fields = [
        Field("object", "Objekt", required=True,
              help="Objekttyp und Instanz, z. B. analog-input,1 oder kurz AI1, AV:3, BI 2, MSV7"),
        Field("property", "Eigenschaft", default="present-value",
              help="Standard present-value. Andere z. B. status-flags, out-of-service, priority-array, units"),
        Field("index", "Array-Index (optional)", "number",
              help="Nur für Array-Eigenschaften, z. B. 8 für priority-array Priorität 8"),
    ]

    def __init__(self, params):
        super().__init__(params)
        self.loop: asyncio.AbstractEventLoop | None = None
        self.thread: threading.Thread | None = None
        self.app = None
        self.addr = None
        self.dev_id: int | None = None
        self.rpm_ok = True
        self._info: dict = {}

    # ------------------------------------------------------------------ Hilfen
    def _timeout(self) -> float:
        try:
            return min(60.0, max(0.5, float(self.params.get("timeout") or 3)))
        except (TypeError, ValueError):
            return 3.0

    def _call(self, coro, timeout: float | None = None):
        """Coroutine im BACnet-Thread ausführen und auf das Ergebnis warten."""
        if self.loop is None:
            raise ConnectionError("nicht verbunden")
        t = timeout or self._timeout() * 2 + 1
        fut = asyncio.run_coroutine_threadsafe(self._guard(coro, t), self.loop)
        try:
            return fut.result(t + 2)
        except _Fail as e:
            raise KeyError(str(e)) from None
        except (asyncio.TimeoutError, TimeoutError):
            fut.cancel()
            raise TimeoutError(f"Gerät {self.addr} antwortet nicht (Timeout). IP, Port, Netz:MAC und Firewall prüfen") from None

    @staticmethod
    async def _guard(coro, t):
        """Anfrage mit Zeitgrenze ausführen und BACnet-Fehler in normale Ausnahmen umwandeln."""
        from bacpypes3.apdu import ErrorRejectAbortNack
        try:
            return await asyncio.wait_for(coro, t)
        except ErrorRejectAbortNack as e:     # erbt von BaseException -> hier in normale Ausnahme umwandeln
            txt = _err_text(e)
            if "no-response" in txt:          # Abort nach Timeout und Wiederholung: Gerät nicht erreichbar
                raise TimeoutError(txt) from None
            raise _Fail(txt) from None

    # ------------------------------------------------------------- Verbindung
    def connect(self):
        from bacpypes3 import settings
        settings.route_aware = True          # Adressen wie 2001:5@192.168.1.10 zulassen
        self.addr = device_address(self.params)
        dev = str(self.params.get("device_id") or "").strip()
        if dev:
            try:
                self.dev_id = int(float(dev))
            except ValueError:
                raise ValueError("Geräte-Instanz muss eine Zahl sein") from None
            if not 0 <= self.dev_id <= 4194302:
                raise ValueError("Geräte-Instanz außerhalb 0…4194302")
        try:
            self.rpm_n = max(1, min(100, int(float(self.params.get("rpm") or 20))))
        except (TypeError, ValueError):
            self.rpm_n = 20
        ready = threading.Event()
        err: list[BaseException] = []
        self.thread = threading.Thread(target=self._run, args=(ready, err), name="bacnet", daemon=True)
        self.thread.start()
        if not ready.wait(15) or err:
            self.disconnect()
            raise ConnectionError(f"BACnet-Anwendung startet nicht: {err[0] if err else 'Timeout'}")
        try:
            if self.dev_id is None:
                self.dev_id = self._who_is()
            self._probe()
        except Exception:
            self.disconnect()
            raise

    def _local_address(self) -> str:
        """Eigene Adresse für den UDP-Socket. BACnet braucht die richtige Netzwerkkarte, daher wird sie
        notfalls ermittelt."""
        p = self.params
        try:
            lport = int(float(p.get("local_port") or 0))
        except (TypeError, ValueError):
            lport = 0
        if not 0 <= lport < 65536:
            raise ValueError("Eigener UDP-Port ungültig")
        lip = str(p.get("local_ip") or "").strip()
        if not lip:
            # Absender-IP Richtung Gerät ermitteln (ohne Paket zu senden)
            import socket
            host = self.addr.rsplit("@", 1)[-1].rsplit(":", 1)[0]
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect((host, 47808))
                lip = s.getsockname()[0]
            except OSError:
                lip = "0.0.0.0"
            finally:
                s.close()
            lip += "/32" if lip.startswith("127.") else "/24"
        elif "/" not in lip:
            lip += "/24"
        if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}/\d{1,2}", lip):
            raise ValueError("Eigene IP ungültig, z. B. 192.168.178.60/24")
        return f"{lip}:{lport}"

    def _run(self, ready: threading.Event, err: list):
        """Thread der Ereignisschleife. ready meldet, dass gestartet wurde, err nimmt einen Startfehler auf."""
        from bacpypes3.app import Application
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)

        async def start():
            try:
                lid = int(float(self.params.get("local_id") or 4194302))
            except (TypeError, ValueError):
                lid = 4194302
            ns = argparse.Namespace(name=f"Datencollector-{lid}", instance=max(0, min(4194302, lid)),
                                    vendoridentifier=999, address=self._local_address(), network=0,
                                    foreign=None, ttl=30, bbmd=None)
            self.app = Application.from_args(ns)
            dev = self.app.device_object
            dev.apduTimeout = int(self._timeout() * 1000)
            dev.numberOfApduRetries = 1
            await asyncio.sleep(0.05)       # UDP-Endpunkt anlegen lassen
        try:
            self.loop.run_until_complete(start())
        except Exception as e:
            err.append(e)
            ready.set()
            self.loop.close()
            return
        ready.set()
        try:
            self.loop.run_forever()
        finally:
            try:
                if self.app is not None:
                    self.app.close()
                pending = asyncio.all_tasks(self.loop)
                for t in pending:
                    t.cancel()
                if pending:
                    self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            except Exception:
                pass
            self.loop.close()

    def disconnect(self):
        loop = self.loop
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(loop.stop)
            except RuntimeError:
                pass
        if self.thread is not None:
            self.thread.join(10)
        self.thread = None
        self.loop = None
        self.app = None

    def _who_is(self) -> int:
        """Geräte-Instanz erfragen, wenn sie nicht eingetragen ist."""
        from bacpypes3.pdu import Address
        addr = Address(self.addr)
        t = self._timeout()

        async def ask():
            return await self.app.who_is(address=addr, timeout=t)
        res = self._call(ask(), t + 2) or []
        for i_am in res:
            try:
                return int(i_am.iAmDeviceIdentifier[1])
            except Exception:
                continue
        raise TimeoutError(f"Kein BACnet-Gerät antwortet auf Who-Is an {self.addr}. IP/Port prüfen oder "
                           "Geräte-Instanz eintragen")

    def _probe(self):
        """Gerät lesen (Verbindungsprobe) und Infos merken."""
        dev = f"device,{self.dev_id}"
        props = ["object-name", "vendor-name", "model-name", "firmware-revision"]
        info = {"Geräte-Instanz": self.dev_id}
        res = self._rpm([(dev, p, None) for p in props])
        if isinstance(res[0], BaseException):
            raise res[0]
        keys = {"object-name": "Name", "vendor-name": "Hersteller", "model-name": "Modell", "firmware-revision": "Firmware"}
        for p, v in zip(props, res):
            if not isinstance(v, BaseException):
                try:
                    info[keys[p]] = to_python(v)
                except Exception:
                    pass
        self._info = info

    def info(self) -> dict:
        return dict(self._info)

    # ------------------------------------------------------------------ Lesen
    def _rpm(self, refs: list[tuple[str, str, int | None]]) -> list:
        """Mehrere (objekt, eigenschaft, index) lesen. Rückgabe: Werte bzw. Exception je Eintrag."""
        from bacpypes3.basetypes import Error as BError, ErrorType as BErrorType
        if not refs:
            return []
        if not self.rpm_ok or self.rpm_n <= 1 or len(refs) == 1:
            return [self._single(*r) for r in refs]
        out = []
        for i in range(0, len(refs), self.rpm_n):
            chunk = refs[i:i + self.rpm_n]
            spec: list = []
            for obj, prop, idx in chunk:
                ref = prop if idx in (None, "") else f"{prop}[{int(idx)}]"
                spec.append((obj, [ref]))
            try:
                res = self._call(self.app.read_property_multiple(self.addr, spec))
            except KeyError as e:
                txt = str(e).lower()
                if any(k in txt for k in ("unrecognized-service", "segmentation", "reject", "abort",
                                          "buffer-overflow", "service-request-denied")):
                    log.info("BACnet %s: ReadPropertyMultiple nicht unterstützt (%s), lese einzeln", self.addr, e)
                    self.rpm_ok = False
                    return out + [self._single(*r) for r in refs[i:]]
                if len(chunk) > 1:       # z. B. unbekanntes Objekt lässt ganze Anfrage scheitern -> einzeln
                    out += [self._single(*r) for r in chunk]
                    continue
                out.append(e)
                continue
            vals = [r[3] for r in res]
            if len(vals) != len(chunk):
                out += [self._single(*r) for r in chunk]
                continue
            for v in vals:
                if isinstance(v, (BError, BErrorType, BaseException)):
                    out.append(KeyError(_err_text(v)))
                else:
                    out.append(v)
        return out

    def _single(self, obj, prop, idx):
        """Eine Eigenschaft lesen, Fehler kommen als Rückgabe. Für Geräte ohne ReadPropertyMultiple."""
        try:
            return self._call(self.app.read_property(self.addr, obj, prop,
                                                     None if idx in (None, "") else int(idx)))
        except (KeyError, TimeoutError, ValueError) as e:
            return e

    @classmethod
    def validate_variable(cls, params: dict) -> None:
        parse_object(params.get("object"))
        prop = str(params.get("property") or "present-value").strip()
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*|\d+", prop):
            raise ValueError(f"Eigenschaft {prop!r} ungültig, z. B. present-value")
        idx = params.get("index")
        if idx not in (None, ""):
            try:
                if int(float(idx)) < 0:
                    raise ValueError
            except (TypeError, ValueError):
                raise ValueError("Array-Index muss eine Zahl ≥ 0 sein") from None

    def read(self, variables):
        """Alle Variablen gesammelt lesen; ungültige Adressen betreffen nur die jeweilige Variable."""
        out, todo = {}, []
        for v in variables:
            try:
                self.validate_variable(v)
                obj = parse_object(v.get("object"))
                prop = str(v.get("property") or "present-value").strip()
                if prop.isdigit():
                    from bacpypes3.basetypes import PropertyIdentifier
                    prop = str(PropertyIdentifier(int(prop)))
                idx = v.get("index")
                todo.append((v["id"], (obj, prop, None if idx in (None, "") else int(float(idx)))))
            except Exception as e:
                out[v["id"]] = e
        vals = self._rpm([r for _, r in todo])
        for (vid, _), val in zip(todo, vals):
            if isinstance(val, BaseException):
                out[vid] = val
                continue
            try:
                out[vid] = to_python(val)
            except Exception as e:
                out[vid] = e
        return out

    # ------------------------------------------------------------------ Suchen
    def _object_list(self) -> list:
        dev = f"device,{self.dev_id}"
        try:
            ol = self._call(self.app.read_property(self.addr, dev, "object-list"), self._timeout() * 4 + 2)
            return list(ol)
        except (KeyError, TimeoutError) as e:
            # ohne Segmentierung passt die Liste nicht in ein Paket -> Länge und Einträge einzeln lesen
            log.info("BACnet %s: Objektliste am Stück nicht lesbar (%s), lese einzeln", self.addr, e)
            n = int(self._call(self.app.read_property(self.addr, dev, "object-list", 0)))
            out = []
            for i in range(1, min(n, MAX_BROWSE) + 1):
                try:
                    out.append(self._call(self.app.read_property(self.addr, dev, "object-list", i)))
                except (KeyError, TimeoutError):
                    continue
            return out

    def browse(self):
        """Objektliste des Geräts mit Name, Beschreibung, Einheit und aktuellem Wert."""
        objs = [o for o in self._object_list() if str(o[0]) in BROWSE_TYPES][:MAX_BROWSE]
        refs = []
        for o in objs:
            oid = f"{o[0]},{o[1]}"
            for p in ("object-name", "description", "units", "present-value"):
                refs.append((oid, p, None))
        vals = self._rpm(refs)
        items, names = [], set()
        for n, o in enumerate(objs):
            typ, inst = str(o[0]), int(o[1])
            name_v, desc_v, unit_v, pv = vals[n * 4:n * 4 + 4]
            name = str(name_v) if not isinstance(name_v, BaseException) else f"{typ}-{inst}"
            desc = str(desc_v) if not isinstance(desc_v, BaseException) and str(desc_v) != name else ""
            unit = ""
            if not isinstance(unit_v, BaseException):
                unit = UNITS.get(str(unit_v), "" if str(unit_v) in ("no-units", "") else str(unit_v))
            try:
                val = "" if isinstance(pv, BaseException) else str(to_python(pv))[:40]
            except Exception:
                val = ""
            label = name + (f" ({unit})" if unit else "") + (f" – {desc}" if desc else "")
            vname = "".join(c if c.isalnum() or c in "._-" else "_" for c in name).strip("_")[:80] or f"{typ}_{inst}"
            if vname in names:
                vname = f"{vname}_{typ}_{inst}"[:80]
            names.add(vname)
            items.append({"group": typ, "name": vname, "label": label,
                          "info": f"{typ},{inst}" + (f" = {val}" if val else "") + (f" {unit}" if unit and val else ""),
                          "params": {"object": f"{typ},{inst}", "property": "present-value"}})
        return items
