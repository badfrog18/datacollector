"""EtherNet/IP (CIP) über die Bibliothek pycomm3 (MIT).

* Allen-Bradley Logix (ControlLogix, CompactLogix, GuardLogix, Micro800): symbolische Tags inkl. Strukturen,
  Arrays und Programm-Tags. Variablen suchen lädt die Tag-Liste der Steuerung.
* Omron NJ/NX: globale Variablen, die in Sysmac Studio als Netzwerkvariable veröffentlicht sind
  (CIP-Dienst Read Tag 0x4C, Datentyp kommt aus der Antwort).
* Generisch: CIP-Objekt-Attribute beliebiger EtherNet/IP-Geräte (Get_Attribute_Single), z. B. Antriebe,
  Gateways, Identity-Objekt.

Tags lassen sich in allen Betriebsarten auch als @Klasse/Instanz/Attribut lesen. Es wird nichts geschrieben.
"""
from __future__ import annotations

import logging
import re
import struct

from .base import ConnectionPlugin, Field

log = logging.getLogger(__name__)

LOGIX = "Allen-Bradley Logix / Micro800"
OMRON = "Omron NJ/NX"
GENERIC = "Generisch (CIP-Objekte)"
FAMILIES = [LOGIX, OMRON, GENERIC]
MAX_BROWSE = 3000
MAX_ARRAY = 64          # größere Arrays bei der Suche nur als ein Eintrag (ganzes Array)

#: CIP-Elementartypen: Code -> (Name, struct-Format oder None)
CIP_TYPES = {
    0xC1: ("BOOL", "<B"), 0xC2: ("SINT", "<b"), 0xC3: ("INT", "<h"), 0xC4: ("DINT", "<i"), 0xC5: ("LINT", "<q"),
    0xC6: ("USINT", "<B"), 0xC7: ("UINT", "<H"), 0xC8: ("UDINT", "<I"), 0xC9: ("ULINT", "<Q"),
    0xCA: ("REAL", "<f"), 0xCB: ("LREAL", "<d"), 0xD1: ("BYTE", "<B"), 0xD2: ("WORD", "<H"),
    0xD3: ("DWORD", "<I"), 0xD4: ("LWORD", "<Q"), 0xD0: ("STRING", None), 0xDA: ("SHORT_STRING", None),
}
FORMATS = {name: fmt for name, fmt in CIP_TYPES.values() if fmt}
DATATYPES = ["auto", "BOOL", "SINT", "INT", "DINT", "LINT", "USINT", "UINT", "UDINT", "ULINT", "REAL", "LREAL",
             "STRING", "SHORT_STRING"]
_ATTR = re.compile(r"^@\s*(0x[0-9A-Fa-f]+|\d+)\s*/\s*(0x[0-9A-Fa-f]+|\d+)\s*/\s*(0x[0-9A-Fa-f]+|\d+)\s*$")
_TAG = re.compile(r"^(Program:[A-Za-z_][\w]*\.)?[A-Za-z_][\w:]*(\[\d+(,\d+){0,2}\])?(\.[A-Za-z_]\w*(\[\d+(,\d+){0,2}\])?|\.\d+)*$")
IDENTITY = [  # (Attribut, Name, Datentyp)
    (1, "Hersteller-ID", "UINT"), (2, "Gerätetyp", "UINT"), (3, "Produktcode", "UINT"),
    (6, "Seriennummer", "UDINT"), (7, "Produktname", "SHORT_STRING"), (5, "Status", "WORD"),
]


def parse_attr(text: str) -> tuple[int, int, int] | None:
    """„@Klasse/Instanz/Attribut“ zerlegen, None wenn es ein normaler Tag-Name ist."""
    m = _ATTR.match(str(text or ""))
    if not m:
        return None
    return tuple(int(x, 0) for x in m.groups())  # type: ignore[return-value]


def decode(data: bytes, dtype: str):
    """Rohdaten eines elementaren CIP-Typs dekodieren (Little Endian)."""
    data = bytes(data or b"")
    if dtype in ("STRING", "SHORT_STRING"):
        if dtype == "SHORT_STRING":
            n = data[0] if data else 0
            raw = data[1:1 + n]
        else:
            n = struct.unpack_from("<H", data)[0] if len(data) >= 2 else 0
            raw = data[2:2 + n]
        return raw.decode("utf-8", "replace").rstrip("\x00")
    fmt = FORMATS.get(dtype)
    if fmt is None:
        # unbekannt: bis 8 Byte als vorzeichenlose Zahl, sonst Hex-Text
        if 0 < len(data) <= 8:
            return int.from_bytes(data, "little")
        return data.hex(" ")
    size = struct.calcsize(fmt)
    if len(data) < size:
        raise ValueError(f"Antwort zu kurz für {dtype} ({len(data)} statt {size} Byte)")
    val = struct.unpack_from(fmt, data)[0]
    if dtype == "BOOL":
        return bool(val)
    return val


def decode_typed(data: bytes, dtype: str = "auto"):
    """Antwort auf Read Tag (0x4C): Typcode (1 Byte) + Länge Zusatzinfo (1 Byte) + Zusatzinfo + Daten."""
    data = bytes(data or b"")
    if len(data) < 2:
        raise ValueError("Antwort ohne Daten")
    code, extra = data[0], data[1]
    payload = data[2 + extra:]
    if dtype and dtype != "auto":
        return decode(payload, dtype)
    if code in CIP_TYPES:
        return decode(payload, CIP_TYPES[code][0])
    if code in (0xA0, 0xA2):
        raise ValueError("Struktur: bitte einzelne Elemente lesen (z. B. Var.Feld)")
    raise ValueError(f"Datentyp 0x{code:02X} nicht unterstützt, bitte Datentyp angeben")


def symbolic_path(tag: str) -> bytes:
    """Tag-Name als gepolsterter EPATH (ANSI Extended Symbol + Element-Segmente) mit Längenbyte (Worte)."""
    out = bytearray()
    for part in tag.split("."):
        m = re.fullmatch(r"([^\[\]]+)(?:\[([\d,]+)\])?", part)
        if not m:
            raise ValueError(f"Tag {tag!r} ungültig")
        name, idx = m.group(1), m.group(2)
        if name.isdigit():          # Bit eines Integers: Var.3 -> Element-Segment
            idx, name = name, None
        if name:
            raw = name.encode("utf-8")
            if len(raw) > 255:
                raise ValueError("Tag-Name zu lang")
            out += bytes([0x91, len(raw)]) + raw + (b"\x00" if len(raw) % 2 else b"")
        for i in (idx.split(",") if idx else []):
            n = int(i)
            if n <= 0xFF:
                out += bytes([0x28, n])
            elif n <= 0xFFFF:
                out += bytes([0x29, 0]) + struct.pack("<H", n)
            else:
                out += bytes([0x2A, 0]) + struct.pack("<I", n)
    return bytes([len(out) // 2]) + bytes(out)


def to_python(v):
    """Werte von pycomm3 in einfache Python-Typen wandeln, Bytes als Hex-Text."""
    if isinstance(v, (bool, int, float, str)) or v is None:
        return v
    if isinstance(v, (bytes, bytearray)):
        return bytes(v).hex(" ")
    if isinstance(v, dict):
        return {str(k): to_python(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [to_python(x) for x in v]
    return str(v)


class EnipPlugin(ConnectionPlugin):
    """EtherNet/IP-Gerät. Je nach Familie anderer Zugriff: Logix über pycomm3, Omron mit eigenem Lesebefehl,
    sonst nur CIP-Attribute."""

    type_id = "enip"
    label = "EtherNet/IP (CIP)"
    description = ("EtherNet/IP für Allen-Bradley ControlLogix/CompactLogix/Micro800 (symbolische Tags, "
                   "Tag-Liste durchsuchen), Omron NJ/NX (veröffentlichte Netzwerkvariablen) und CIP-Objekt-Attribute "
                   "beliebiger EtherNet/IP-Geräte.")
    supports_browse = True
    default_port = 44818
    connection_fields = [
        Field("host", "IP-Adresse", required=True),
        Field("family", "Steuerung", "select", LOGIX, options=FAMILIES,
              help="Logix: Tag-Liste wird beim Verbinden geladen. Omron: nur Variablen, die in Sysmac Studio als "
                   "Netzwerkvariable (Veröffentlichen: Eingang/Ausgang) markiert sind. Generisch: @Klasse/Instanz/Attribut."),
        Field("route", "Slot bzw. CIP-Route (optional)",
              help="ControlLogix: Slot der CPU, z. B. 1 (leer = 0). Komplexe Route z. B. backplane/2/enet/10.0.0.5/backplane/0. "
                   "CompactLogix, Micro800, Omron: leer lassen."),
        Field("port", "Port", "number", 44818),
        Field("program_tags", "Programm-Tags laden (Logix)", "bool", True,
              help="Aus: nur Controller-Tags, schnellerer Verbindungsaufbau bei sehr vielen Programm-Tags"),
        Field("timeout", "Timeout (s)", "number", 5),
    ]
    variable_fields = [
        Field("tag", "Tag / Adresse", required=True,
              help="Logix: Motor.Speed, Program:Main.Zaehler, Werte[3], Status.5 (Bit). Omron: Variablenname. "
                   "Alle: @Klasse/Instanz/Attribut, z. B. @1/1/7 (Produktname)"),
        Field("datatype", "Datentyp", "select", "auto", options=DATATYPES,
              help="auto: Logix und Omron liefern den Typ selbst. Für @Klasse/Instanz/Attribut angeben (auto = Zahl bis 8 Byte)."),
    ]

    def __init__(self, params):
        super().__init__(params)
        self.plc = None
        self.family = params.get("family") or LOGIX
        if self.family not in FAMILIES:
            self.family = LOGIX

    # ------------------------------------------------------------- Verbindung
    def _path(self) -> str:
        p = self.params
        host = str(p.get("host") or "").strip()
        if not host:
            raise ValueError("IP-Adresse fehlt")
        if not re.fullmatch(r"[A-Za-z0-9.\-]+", host):
            raise ValueError("IP-Adresse ungültig")
        try:
            port = int(float(p.get("port") or 44818))
        except (TypeError, ValueError):
            raise ValueError("Port ungültig") from None
        if not 0 < port < 65536:
            raise ValueError("Port ungültig")
        base = host if port == 44818 else f"{host}:{port}"
        route = str(p.get("route") or "").strip().strip("/")
        if route and not re.fullmatch(r"[A-Za-z0-9./]+", route):
            raise ValueError("CIP-Route ungültig, z. B. 1 oder backplane/2/enet/10.0.0.5/backplane/0")
        return f"{base}/{route}" if route else base

    def _timeout(self) -> float:
        """Zeitgrenze in s, 0,5 bis 60."""
        try:
            return min(60.0, max(0.5, float(self.params.get("timeout") or 5)))
        except (TypeError, ValueError):
            return 5.0

    def connect(self):
        from pycomm3 import CIPDriver, LogixDriver
        path = self._path()
        if self.family == LOGIX:
            prog = self.params.get("program_tags")
            prog = True if prog is None else str(prog).lower() not in ("false", "0", "aus", "")
            plc = LogixDriver(path, init_program_tags=prog)
        else:
            plc = CIPDriver(path)
        plc.socket_timeout = self._timeout()
        try:
            if not plc.open():
                raise ConnectionError("Verbindung abgelehnt (RegisterSession)")
        except Exception as e:
            try:
                plc.close()
            except Exception:
                pass
            raise ConnectionError(f"EtherNet/IP: {e}") from e
        self.plc = plc

    def disconnect(self):
        if self.plc is not None:
            try:
                self.plc.close()
            except Exception:
                pass
            self.plc = None

    def info(self) -> dict:
        plc = self.plc
        if plc is None:
            return {}
        try:
            i = dict(getattr(plc, "info", None) or getattr(plc, "_info", None) or {})
        except Exception:
            i = {}
        out = {}
        for k in ("product_name", "vendor", "revision", "serial", "name", "keyswitch"):
            if i.get(k) not in (None, ""):
                out[k] = to_python(i[k])
        if self.family == LOGIX and hasattr(plc, "tags"):
            out["Tags"] = len(plc.tags)
        elif not out:
            try:
                out["product_name"] = self._attr(1, 1, 7, "SHORT_STRING")
            except Exception:
                pass
        return out

    # ------------------------------------------------------------------ Lesen
    @classmethod
    def validate_variable(cls, params: dict) -> None:
        tag = str(params.get("tag") or "").strip()
        if not tag:
            raise ValueError("Tag fehlt")
        if tag.startswith("@"):
            if parse_attr(tag) is None:
                raise ValueError("Adresse @Klasse/Instanz/Attribut ungültig, z. B. @1/1/7 oder @0x01/1/7")
            return
        if not _TAG.match(tag):
            raise ValueError(f"Tag {tag!r} ungültig, z. B. Motor.Speed, Werte[3] oder Program:Main.Zaehler")
        dt = params.get("datatype") or "auto"
        if dt not in DATATYPES:
            raise ValueError(f"Datentyp {dt!r} unbekannt")

    def _conn_err(self, err: str) -> bool:
        """Deutet der Fehlertext auf eine verlorene Verbindung hin? pycomm3 liefert keine eigene Fehlerart
        dafür."""
        e = (err or "").lower()
        return any(k in e for k in ("socket", "connection", "timed out", "timeout", "broken pipe", "not connected",
                                    "forward open", "session"))

    def _attr(self, cls_, inst, attr, dtype):
        """CIP-Attribut lesen (Dienst 0x0E, Get_Attribute_Single)."""
        # mit Route (ControlLogix-Rack): Unconnected Send über die Route, sonst direkt an das Gerät
        routed = bool(str(self.params.get("route") or "").strip())
        tag = self.plc.generic_message(service=0x0E, class_code=cls_, instance=inst, attribute=attr,
                                       connected=False, unconnected_send=routed, route_path=routed,
                                       name=f"@{cls_}/{inst}/{attr}")
        if tag.error:
            raise (TimeoutError if self._conn_err(tag.error) else KeyError)(f"CIP: {tag.error}")
        return decode(tag.value, dtype if dtype != "auto" else "")

    def _omron(self, tag: str, dtype: str):
        """Omron-Variable über ihren Namen lesen (Dienst 0x4C). pycomm3 kann das nur für Logix, daher das
        eigene Paket."""
        from pycomm3.cip_driver import with_forward_open
        from pycomm3.packets.cip import GenericConnectedRequestPacket
        path = symbolic_path(tag)

        class ReadTag(GenericConnectedRequestPacket):
            def _setup_message(self):
                super(GenericConnectedRequestPacket, self)._setup_message()
                self._msg += [b"\x4C", path, struct.pack("<H", 1)]

        from pycomm3.exceptions import ResponseError
        plc = self.plc
        try:
            with_forward_open(lambda _: None)(plc)
        except ResponseError as e:
            raise ConnectionError(f"Forward Open abgelehnt: {e}") from e
        req = ReadTag(plc._sequence, 0x4C, 0, 0)
        resp = plc.send(req)
        if not resp:
            err = str(resp.error)
            if "destination unknown" in err.lower() or "path segment" in err.lower():
                err += " (Variable unbekannt oder nicht als Netzwerkvariable veröffentlicht)"
            raise (TimeoutError if self._conn_err(err) else KeyError)(f"CIP: {err}")
        return decode_typed(resp.data, dtype)

    def read(self, variables):
        """Logix-Tags gesammelt lesen, alles andere einzeln."""
        from pycomm3.exceptions import CommError
        out: dict = {}
        logix: list[tuple[int, str]] = []
        for v in variables:
            vid = v["id"]
            try:
                self.validate_variable(v)
                tag = str(v.get("tag")).strip()
                dtype = v.get("datatype") or "auto"
                at = parse_attr(tag)
                if at:
                    out[vid] = self._attr(*at, dtype)
                elif self.family == LOGIX:
                    logix.append((vid, tag))
                elif self.family == OMRON:
                    out[vid] = self._omron(tag, dtype)
                else:
                    raise ValueError("Generisch: Adresse als @Klasse/Instanz/Attribut angeben")
            except (CommError, OSError) as e:
                raise ConnectionError(f"EtherNet/IP: {e}") from e
            except Exception as e:
                out[vid] = e
        if logix:
            try:
                res = self.plc.read(*[t for _, t in logix])
            except (CommError, OSError) as e:
                raise ConnectionError(f"EtherNet/IP: {e}") from e
            if not isinstance(res, list):
                res = [res]
            for (vid, tag), r in zip(logix, res):
                if r.error:
                    err = str(r.error)
                    if "tag doesn't exist" in err.lower() or "invalid tag" in err.lower() or "not found" in err.lower():
                        out[vid] = KeyError(f"Tag {tag!r} nicht gefunden")
                    else:
                        out[vid] = (TimeoutError if self._conn_err(err) else ValueError)(f"CIP: {err}")
                else:
                    out[vid] = to_python(r.value)
        return out

    # ------------------------------------------------------------------ Suchen
    def browse(self):
        if self.family == LOGIX:
            return self._browse_logix()
        items = []
        for attr, label, dt in IDENTITY:
            try:
                val = self._attr(1, 1, attr, dt)
            except Exception:
                continue
            items.append({"group": "Identity", "name": f"identity.{label}", "label": label,
                          "info": str(val)[:40], "params": {"tag": f"@1/1/{attr}", "datatype": dt}})
        return items

    def _browse_logix(self):
        items: list[dict] = []
        tags = getattr(self.plc, "tags", {}) or {}

        def add(group, name, typ, info=""):
            if len(items) >= MAX_BROWSE:
                return
            items.append({"group": group, "name": name.replace("Program:", "").replace(":", "_")[:120],
                          "label": name, "info": (f"{typ} {info}").strip()[:60],
                          "params": {"tag": name, "datatype": "auto"}})

        def walk(group, name, dtype, depth):
            if len(items) >= MAX_BROWSE:
                return
            if isinstance(dtype, dict):
                tname = dtype.get("name", "")
                if dtype.get("string") or depth >= 4:
                    add(group, name, tname)
                    return
                internal = dtype.get("internal_tags") or {}
                for attr in dtype.get("attributes") or list(internal):
                    if attr.startswith("_") or attr.startswith("ZZZZZZZZZZ"):
                        continue          # versteckte Hilfselemente von Logix
                    d = internal.get(attr) or {}
                    sub = d.get("data_type")
                    dim = (d.get("array") or 0)
                    if dim and d.get("tag_type") == "atomic":
                        add(group, f"{name}.{attr}", f"{sub}[{dim}]", "Array")
                    elif d.get("tag_type") == "struct":
                        walk(group, f"{name}.{attr}", sub, depth + 1)
                    else:
                        add(group, f"{name}.{attr}", str(sub or ""))
            else:
                add(group, name, str(dtype or ""))

        for tname, d in sorted(tags.items()):
            if str(d.get("external_access", "")).lower() == "none":
                continue
            group = tname.split(".")[0] if tname.startswith("Program:") else "Controller"
            dtype = d.get("data_type")
            dims = [x for x in (d.get("dimensions") or []) if x]
            if dims:
                n = 1
                for x in dims:
                    n *= x
                if len(dims) == 1 and n <= MAX_ARRAY and d.get("tag_type") == "atomic":
                    for i in range(n):
                        add(group, f"{tname}[{i}]", str(dtype))
                else:
                    tn = dtype.get("name") if isinstance(dtype, dict) else dtype
                    add(group, tname, f"{tn}[{'x'.join(map(str, dims))}]", "Array")
                continue
            walk(group, tname, dtype, 0)
        return items
