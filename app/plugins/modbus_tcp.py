"""Modbus TCP und gemeinsame Modbus-Logik (Bibliothek: pymodbus).

Liest Holding-/Input-Register, Coils und diskrete Eingänge. Benachbarte Register
werden zu Blöcken zusammengefasst (max. 120 Register pro Anfrage).
"""
from __future__ import annotations

import math
import struct
import threading

from .base import ConnectionPlugin, Field
from . import _modbus_templates as tpl

TYPES = {
    # name: (Register, struct-Format)
    "INT16": (1, "h"), "UINT16": (1, "H"),
    "INT32": (2, "i"), "UINT32": (2, "I"), "FLOAT32": (2, "f"),
    "INT64": (4, "q"), "UINT64": (4, "Q"), "FLOAT64": (4, "d"),
    "BOOL": (1, None), "STRING": (None, None),
}
REG_TYPES = {"Holding Register (FC3)": "holding", "Input Register (FC4)": "input",
             "Coil (FC1)": "coil", "Diskreter Eingang (FC2)": "discrete"}
ORDERS = ["ABCD (Big Endian)", "CDAB (Word Swap)", "BADC (Byte Swap)", "DCBA (Little Endian)"]
MAX_REGS = 120
MAX_BITS = 1000


def _decode(regs: list[int], dtype: str, order: str, bit=None, length=None):
    """Register in einen Wert wandeln. order nennt die Reihenfolge der Bytes (ABCD = Big-Endian); viele
    Geräte tauschen Worte, manche auch Bytes."""
    if dtype == "BOOL":
        return bool((regs[0] >> int(bit or 0)) & 1)
    code = order[:4]
    words = list(regs)
    if code in ("CDAB", "DCBA"):
        words = words[::-1]
    raw = b"".join(w.to_bytes(2, "big") for w in words)
    if code in ("BADC", "DCBA"):
        raw = b"".join(raw[i:i + 2][::-1] for i in range(0, len(raw), 2))
    if dtype == "STRING":
        return raw.split(b"\0", 1)[0].decode("utf-8", "replace").strip()
    return struct.unpack(">" + TYPES[dtype][1], raw)[0]


def _runs(chunk):
    """Block an Lücken teilen: nur unmittelbar anschließende (oder überlappende) Register bleiben zusammen."""
    runs, end = [], None
    for it in chunk:
        if end is not None and it[1] <= end:
            runs[-1].append(it)
            end = max(end, it[1] + it[2])
        else:
            runs.append([it])
            end = it[1] + it[2]
    return runs


def _to_int(text):
    """Zahl aus einer Eingabe, dezimal oder hexadezimal mit 0x; None bei leerem Text."""
    text = str(text).strip()
    if not text:
        return None
    return int(text, 16) if text.lower().startswith("0x") else int(float(text))


def _invalid_for(dtype, invalid):
    """Ungültig-Rohwert an die Vorzeichenbehandlung des Datentyps anpassen (0x8000 -> -32768 bei INT16)."""
    bits = {"INT16": 16, "INT32": 32, "INT64": 64}.get(dtype)
    if bits and invalid >= 2 ** (bits - 1):
        invalid -= 2 ** bits
    return invalid


ORDER_FIELD = Field("byte_order", "Byte-/Wortreihenfolge", "select", ORDERS[0], options=ORDERS,
                    help="Für 32/64-Bit-Werte. Meist ABCD, manche Geräte CDAB.")
BASE_FIELD = Field("address_base", "Adressierung", "select", "0-basiert", options=["0-basiert", "1-basiert"],
                   help="1-basiert: Adresse 1 im Handbuch = Register 0 im Protokoll")
TEMPLATE_FIELD = Field("template", "Gerätevorlage", "select", tpl.NONE, options=[tpl.NONE] + list(tpl.TEMPLATES),
                       help="Mit Vorlage listet 'Variablen suchen' die passenden Register zum Übernehmen")


class _ModbusBase(ConnectionPlugin):
    """Gemeinsame Logik für TCP und RTU; Unterklassen liefern nur den Client."""

    supports_browse = True
    variable_fields = [
        Field("register_type", "Registertyp", "select", "Holding Register (FC3)", options=list(REG_TYPES)),
        Field("address", "Adresse", "number", required=True, help="Registernummer laut Handbuch"),
        Field("datatype", "Datentyp", "select", "UINT16", options=list(TYPES)),
        Field("bit", "Bit (nur BOOL aus Register)", "number", help="0–15, leer = Bit 0"),
        Field("length", "Länge (Register, nur STRING)", "number", 8),
        Field("byte_order", "Reihenfolge abweichend", "select", "wie Verbindung", options=["wie Verbindung"] + ORDERS),
        Field("unit_id", "Unit-ID abweichend", "number", help="Leer = wie Verbindung"),
        Field("sf_address", "Skalierungsregister (SunSpec)", "number",
              help="Adresse eines INT16-Skalierungsfaktors: Wert = Rohwert × 10^SF. Leer = keiner"),
        Field("invalid", "Ungültiger Rohwert", help="z. B. 0x8000 oder 0xFFFFFFFF: dieser Wert wird nicht geschrieben"),
    ]

    def __init__(self, params):
        super().__init__(params)
        self.client = None
        self.lock = threading.Lock()
        self._single = False  # Gerät lehnt Blockabfragen ab (z. B. KEBA: max. 1 Wert pro Anfrage)
        self._no_gaps = False  # Gerät lehnt nur Blöcke mit nicht belegten Registern ab (z. B. Siemens PAC)

    def _make_client(self):
        raise NotImplementedError

    def connect(self):
        self.client = self._make_client()

    def disconnect(self):
        if self.client is not None:
            try:
                self.client.close()
            except Exception:
                pass
            self.client = None

    def browse(self):
        """Modbus kann Register nicht auflisten, daher die Einträge der gewählten Gerätevorlage."""
        return tpl.browse_items(str(self.params.get("template") or ""), self.params.get("address_base"))

    def _norm(self, v):
        """Einstellungen einer Variable prüfen und in (Art, Unit, Adresse, Anzahl, Typ) umrechnen."""
        rtype = REG_TYPES.get(v.get("register_type") or "Holding Register (FC3)", v.get("register_type") or "holding")
        dtype = (v.get("datatype") or "UINT16").upper()
        if dtype not in TYPES:
            raise ValueError(f"Unbekannter Datentyp {dtype}")
        if v.get("address") in (None, ""):
            raise ValueError("Adresse fehlt")
        addr = int(v["address"]) - (1 if self.params.get("address_base") == "1-basiert" else 0)
        if addr < 0:
            raise ValueError("Adresse < 0")
        unit = int(v.get("unit_id") or self.params.get("unit_id") or 1)
        if rtype in ("coil", "discrete"):
            count = 1
        elif dtype == "STRING":
            count = int(v.get("length") or 8)
        else:
            count = TYPES[dtype][0]
        return rtype, unit, addr, count, dtype

    def _request(self, rtype, unit, start, count):
        """Eine Leseanfrage; Fehlerantworten des Geräts werden zur Ausnahme."""
        c = self.client
        fn = {"holding": c.read_holding_registers, "input": c.read_input_registers,
              "coil": c.read_coils, "discrete": c.read_discrete_inputs}[rtype]
        rr = fn(start, count=count, device_id=unit)
        if rr.isError():
            raise IOError(f"Modbus-Fehler bei {rtype} {start}+{count} (Unit {unit}): {rr}")
        return rr.bits[:count] if rtype in ("coil", "discrete") else rr.registers

    def read(self, variables):
        """Lesen und SunSpec-Skalierung anwenden: Bei SunSpec steht der Zehnerexponent in einem eigenen
        Register."""
        if self.client is None or not self.client.connected:
            raise ConnectionError("Modbus-Verbindung getrennt")
        # SunSpec-Skalierungsregister als zusätzliche INT16-Werte mitlesen
        extra, sf_of = {}, {}
        for v in variables:
            if v.get("sf_address") not in (None, ""):
                try:
                    key = f"__sf_{v.get('register_type')}_{v.get('unit_id')}_{int(v['sf_address'])}"
                except (TypeError, ValueError):
                    continue
                extra[key] = {"id": key, "register_type": v.get("register_type"), "address": v["sf_address"],
                              "datatype": "INT16", "unit_id": v.get("unit_id")}
                sf_of[v["id"]] = key
        with self.lock:
            raw = self._read_raw(list(variables) + list(extra.values()))
        results = {}
        for v in variables:
            vid = v["id"]
            if vid not in raw:
                continue
            val = raw[vid]
            if isinstance(val, Exception):
                results[vid] = val
                continue
            if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
                continue  # nicht verfügbar -> nichts schreiben
            try:
                inv = _to_int(v.get("invalid") or "")
            except ValueError:
                results[vid] = ValueError(f"Ungültiger Rohwert-Eintrag {v.get('invalid')!r}")
                continue
            if inv is not None and isinstance(val, int) and not isinstance(val, bool) \
                    and val == _invalid_for((v.get("datatype") or "").upper(), inv):
                continue
            if vid in sf_of:
                sf = raw.get(sf_of[vid])
                if isinstance(sf, Exception):
                    results[vid] = IOError(f"Skalierungsregister: {sf}")
                    continue
                if sf == -32768:
                    continue
                val = val / (10.0 ** -sf) if sf < 0 else val * (10.0 ** sf)
            results[vid] = val
        return results

    def _try_run(self, rtype, unit, runs):
        """Prüfen, ob das Gerät einen lückenlosen Block liefert. Besteht jeder Block nur aus einem Wert, ist
        nichts zu prüfen: Dann wird ohnehin einzeln gelesen."""
        run = max(runs, key=len)
        if len(run) == 1:
            return True
        try:
            self._request(rtype, unit, run[0][1], max(a + n for _, a, n, _ in run) - run[0][1])
            return True
        except Exception:
            if not self.client.connected:
                raise
            return False

    def _read_raw(self, variables):
        """Benachbarte Adressen zu möglichst wenigen Anfragen zusammenfassen."""
        results, groups = {}, {}
        for v in variables:
            try:
                rtype, unit, addr, count, dtype = self._norm(v)
                groups.setdefault((rtype, unit), []).append((v, addr, count, dtype))
            except Exception as e:
                results[v["id"]] = e
        order = self.params.get("byte_order") or ORDERS[0]
        for (rtype, unit), items in groups.items():
            items.sort(key=lambda x: x[1])
            limit = (MAX_BITS if rtype in ("coil", "discrete")
                     else tpl.MAX_REGS.get(str(self.params.get("template")), MAX_REGS))
            chunks, cur = [], []
            for it in items:
                if cur and (it[1] + it[2] - cur[0][1] > limit):
                    chunks.append(cur)
                    cur = []
                cur.append(it)
            if cur:
                chunks.append(cur)
            if self._no_gaps:
                chunks = [r for c in chunks for r in _runs(c)]
            if self._single:
                chunks = [[it] for c in chunks for it in c]
            queue = list(chunks)
            while queue:
                chunk = queue.pop(0)
                start = chunk[0][1]
                end = max(a + n for _, a, n, _ in chunk)
                try:
                    data = self._request(rtype, unit, start, end - start)
                except Exception:
                    if not self.client.connected:
                        raise
                    # Block mit Lücken abgelehnt -> zuerst ohne die nicht belegten Register dazwischen versuchen
                    runs = _runs(chunk)
                    if len(runs) > 1 and self._try_run(rtype, unit, runs):
                        self._no_gaps = True
                        queue = runs + [r for c in queue for r in _runs(c)]
                        continue
                    # sonst einzeln versuchen
                    data = None
                    if len(chunk) > 1:
                        ok = 0
                        for v, a, n, dtype in chunk[:3]:
                            try:
                                self._request(rtype, unit, a, n)
                                ok += 1
                            except Exception:
                                pass
                        if ok == min(3, len(chunk)):
                            self._single = True  # einzeln klappt, Block nicht -> ab jetzt immer einzeln
                for v, a, n, dtype in chunk:
                    try:
                        part = data[a - start:a - start + n] if data is not None else self._request(rtype, unit, a, n)
                        if rtype in ("coil", "discrete"):
                            results[v["id"]] = bool(part[0])
                        else:
                            vo = v.get("byte_order")
                            results[v["id"]] = _decode(part, dtype, vo if vo in ORDERS else order, v.get("bit"), v.get("length"))
                    except Exception as e:
                        results[v["id"]] = e
        return results


class ModbusTcpPlugin(_ModbusBase):
    """Modbus TCP: jede Verbindung mit eigenem Client."""

    type_id = "modbus_tcp"
    label = "Modbus TCP"
    description = ("Wechselrichter, Zähler, Wärmepumpen usw. über Modbus TCP (Port 502). "
                   "Gerätevorlagen für Wechselrichter, Zähler, Wallboxen und Wärmepumpen.")
    connection_fields = [
        Field("host", "IP-Adresse", required=True),
        Field("port", "Port", "number", 502),
        Field("unit_id", "Unit-ID / Slave-ID", "number", 1, help="SMA: 3, Fronius/SolarEdge: 1"),
        TEMPLATE_FIELD,
        ORDER_FIELD,
        BASE_FIELD,
        Field("timeout", "Timeout (s)", "number", 3),
    ]

    def _make_client(self):
        from pymodbus.client import ModbusTcpClient
        p = self.params
        c = ModbusTcpClient(p["host"].strip(), port=int(p.get("port") or 502), timeout=float(p.get("timeout") or 3),
                            retries=1, reconnect_delay=0)
        if not c.connect():
            raise ConnectionError(f"Modbus-Gerät {p['host']}:{p.get('port') or 502} nicht erreichbar")
        return c
