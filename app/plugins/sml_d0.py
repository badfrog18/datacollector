"""Stromzähler über optischen Lesekopf: SML (binär, moderne Zähler) und D0 / IEC 62056-21 (Text).

Anschluss seriell (USB-Lesekopf, z. B. /dev/ttyUSB0) oder über TCP (z. B. ser2net,
WLAN-Leseköpfe mit Transparent-Modus). Variablen werden per OBIS-Kennzahl gewählt.
"""
from __future__ import annotations

import re
import time

from .. import meter
from .base import ConnectionPlugin, Field, serial_device, timeout_s

SML, D0 = "SML (binär)", "D0 / IEC 62056-21 (Text)"
SERIAL, TCP = "Seriell (USB-Lesekopf)", "TCP (ser2net, WLAN-Lesekopf)"
FORMATS = {"automatisch": None, "8N1": (8, "N", 1), "7E1": (7, "E", 1)}
_D0_LINE = re.compile(r"^([0-9A-Za-z\-:.*&]+)\(([^)]*)\)")

NAMES = {
    "1.8.0": "Bezug gesamt", "1.8.1": "Bezug Tarif 1", "1.8.2": "Bezug Tarif 2",
    "2.8.0": "Einspeisung gesamt", "2.8.1": "Einspeisung Tarif 1", "2.8.2": "Einspeisung Tarif 2",
    "16.7.0": "Wirkleistung aktuell", "1.7.0": "Bezugsleistung", "2.7.0": "Einspeiseleistung",
    "36.7.0": "Leistung L1", "56.7.0": "Leistung L2", "76.7.0": "Leistung L3",
    "32.7.0": "Spannung L1", "52.7.0": "Spannung L2", "72.7.0": "Spannung L3",
    "31.7.0": "Strom L1", "51.7.0": "Strom L2", "71.7.0": "Strom L3", "14.7.0": "Netzfrequenz",
    "96.1.0": "Zählernummer", "0.0.0": "Zählernummer", "96.50.1": "Hersteller",
}


def norm_obis(code: str) -> str:
    """'1-0:1.8.0*255', '1-0:1.8.0', '0100010800ff' -> '1-0:1.8.0'. Kurzform '1.8.0' bleibt kurz."""
    c = (code or "").strip()
    if re.fullmatch(r"[0-9a-fA-F]{12}", c):
        b = bytes.fromhex(c)
        return f"{b[0]}-{b[1]}:{b[2]}.{b[3]}.{b[4]}"
    c = c.split("*")[0].split("&")[0]
    return c


def short(code: str) -> str:
    """OBIS-Kennzahl ohne Medium und Kanal: „1-0:1.8.0“ wird zu „1.8.0“."""
    return code.split(":", 1)[-1]


def lookup(values: dict, wanted: str):
    """Wert zu einer OBIS-Kennzahl. Lange und kurze Schreibweise passen zueinander, weil D0-Zähler oft nur
    die kurze senden."""
    w = norm_obis(wanted)
    if w in values:
        return values[w]
    # Kurzform (ohne A-B, z. B. 1.8.0) auf einer Seite: über C.D.E vergleichen
    for k, v in values.items():
        if (":" not in w or ":" not in k) and short(k) == short(w):
            return v
    raise KeyError(f"OBIS {wanted} nicht im Telegramm")


def parse_d0(text: str) -> dict:
    """D0-Telegramm (Text) in {OBIS: (Wert, Einheit)} zerlegen; kommt eine Kennzahl doppelt, zählt die erste."""
    out = {}
    for line in text.splitlines():
        m = _D0_LINE.match(line.strip(" \t\r\n\x02\x03"))
        if not m:
            continue
        code, val = norm_obis(m.group(1)), m.group(2)
        num, _, unit = val.partition("*")
        try:
            v = float(num)
        except ValueError:
            v = num.strip()
        out.setdefault(code, (v, unit.strip()))
    return out


class SmlD0Plugin(ConnectionPlugin):
    """Zähler-Lesekopf, direkt an der Schnittstelle oder über ein Netzwerk-Gateway."""

    type_id = "sml_d0"
    label = "Stromzähler (SML/D0-Lesekopf)"
    description = ("Liest moderne Messeinrichtungen und Stromzähler über einen optischen IR-Lesekopf "
                   "(SML oder D0). Variablen suchen zeigt alle OBIS-Werte des Zählers.")
    supports_browse = True
    connection_fields = [
        Field("protocol", "Protokoll", "select", SML, options=[SML, D0],
              help="Die meisten modernen Zähler (eHZ, ISKRA, EasyMeter, Logarex) senden SML"),
        Field("mode", "Anschluss", "select", SERIAL, options=[SERIAL, TCP]),
        Field("serial_port", "Schnittstelle", help="Linux/Docker: /dev/ttyUSB0, Windows: COM4"),
        Field("host", "IP (nur TCP)"),
        Field("port", "Port (nur TCP)", "number", 8888),
        Field("baudrate", "Baudrate", "select", "9600", options=["300", "1200", "2400", "4800", "9600", "19200"],
              help="SML: fast immer 9600. D0: oft 300 (Abfrage) oder 9600"),
        Field("data_format", "Datenformat", "select", "automatisch", options=list(FORMATS),
              help="automatisch: SML 8N1, D0 7E1"),
        Field("d0_request", "D0: Abfrage senden (/?!)", "select", "ja", options=["ja", "nein"],
              help="nein bei Zählern, die von selbst senden"),
        Field("timeout", "Wartezeit auf Telegramm (s)", "number", 10),
    ]
    variable_fields = [
        Field("obis", "OBIS-Kennzahl", required=True,
              help="z. B. 1-0:1.8.0 (Bezug), 1-0:2.8.0 (Einspeisung), 1-0:16.7.0 (Leistung)"),
        Field("datatype", "Datentyp", "select", "zahl", options=["zahl", "text"]),
    ]

    def __init__(self, params):
        super().__init__(params)
        self.ser = None

    def endpoint(self):
        if (self.params.get("mode") or SERIAL) == SERIAL:
            return {"serial": serial_device(self.params.get("serial_port"))}
        return super().endpoint()

    def connect(self):
        import serial
        p = self.params
        proto = p.get("protocol") or SML
        fmt = FORMATS.get(p.get("data_format") or "automatisch") or ((8, "N", 1) if proto == SML else (7, "E", 1))
        if p.get("mode") == TCP:
            if not (p.get("host") or "").strip():
                raise ValueError("IP fehlt")
            url = f"socket://{p['host'].strip()}:{int(p.get('port') or 8888)}"
        else:
            url = serial_device(p.get("serial_port"))
            if not url:
                raise ValueError("Schnittstelle fehlt (z. B. /dev/ttyUSB0 oder COM4)")
        self.ser = serial.serial_for_url(url, baudrate=int(p.get("baudrate") or 9600), bytesize=fmt[0],
                                         parity=fmt[1], stopbits=fmt[2], timeout=0.5)
        self._telegram()  # Probe: es muss ein Telegramm ankommen

    def disconnect(self):
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
            self.ser = None

    def _telegram(self) -> dict:
        """Wartet auf ein vollständiges Telegramm. Ergebnis: {obis: (wert, einheit)}."""
        p = self.params
        deadline = time.monotonic() + timeout_s(p, 10, 120)   # langsame D0-Zähler (300 Baud) brauchen lange
        try:
            self.ser.reset_input_buffer()
        except Exception:
            pass
        if (p.get("protocol") or SML) == SML:
            from ._sml import StreamReader, obis_values
            reader = StreamReader()
            last_err = None
            while time.monotonic() < deadline:
                chunk = self.ser.read(512)
                if not chunk:
                    continue
                reader.add(chunk)
                while True:
                    frame = reader.get_frame()
                    if frame is None:
                        break
                    try:
                        out = obis_values(frame)
                    except Exception as e:  # CRC-Fehler o. Ä. -> nächstes Telegramm abwarten
                        last_err = e
                        continue
                    if out:
                        return out
            raise TimeoutError("Kein gültiges SML-Telegramm empfangen" + (f" ({last_err})" if last_err else "")
                               + " – Lesekopf, Baudrate und Protokoll prüfen")
        # D0
        if (p.get("d0_request") or "ja") == "ja":
            self.ser.write(b"/?!\r\n")
        buf = b""
        while time.monotonic() < deadline:
            chunk = self.ser.read(256)
            if not chunk:
                continue
            buf = (buf + chunk)[-65536:]   # ein Telegramm hat wenige KB; ohne Ende-Zeichen nicht endlos sammeln
            text = buf.decode("ascii", "replace")
            start = text.rfind("/", 0, text.rfind("!") if "!" in text else len(text))
            end = text.find("!", max(start, 0))
            if start >= 0 and end > start:
                vals = parse_d0(text[start:end])
                if vals:
                    return vals
        raise TimeoutError("Kein vollständiges D0-Telegramm empfangen – Lesekopf, Baudrate, Datenformat prüfen")

    def read(self, variables):
        """Ein Telegramm enthält alle Werte, daher genügt einmal lesen."""
        values = self._telegram()
        out = {}
        for v in variables:
            try:
                val, _unit = lookup(values, v.get("obis") or "")
                if (v.get("datatype") or "zahl") == "text":
                    out[v["id"]] = str(val)
                elif isinstance(val, (int, float)) and not isinstance(val, bool):
                    out[v["id"]] = float(val)
                else:
                    raise ValueError(f"Kein Zahlenwert: {val!r} (Datentyp 'text' wählen)")
            except Exception as e:
                out[v["id"]] = e
        return out

    def browse(self):
        """Alle Kennzahlen aus einem Telegramm; Zählerstände werden gleich als Zähler vorbelegt."""
        items = []
        for code, (val, unit) in sorted(self._telegram().items()):
            name = NAMES.get(short(code), "")
            it = {"name": (name or code).lower().replace(" ", "_").replace("-", "_").replace(":", "_"),
                  "label": f"{code}  {name}".strip(), "info": f"{val} {unit}".strip()[:40],
                  "params": {"obis": code, "datatype": "zahl" if isinstance(val, (int, float)) else "text"}}
            if unit and isinstance(val, (int, float)):
                it["unit"] = unit.strip()
            m = meter.obis_preset(code, unit) if isinstance(val, (int, float)) else None
            if m:
                it["meter"] = m       # Zählerstand: gleich als Zähler vorbelegen
            items.append(it)
        return items
