"""Gemeinsame Hilfen für S7-Plugins: absolute Adressen parsen und Bytes dekodieren."""
from __future__ import annotations

import re
import struct
from dataclasses import dataclass

DATATYPES = {
    # name: (bytes, struct-format)
    "BOOL": (1, None),
    "BYTE": (1, ">B"), "USINT": (1, ">B"), "SINT": (1, ">b"), "CHAR": (1, None),
    "WORD": (2, ">H"), "UINT": (2, ">H"), "INT": (2, ">h"),
    "DWORD": (4, ">I"), "UDINT": (4, ">I"), "DINT": (4, ">i"), "REAL": (4, ">f"),
    "LWORD": (8, ">Q"), "ULINT": (8, ">Q"), "LINT": (8, ">q"), "LREAL": (8, ">d"),
}
DATATYPE_NAMES = ["auto"] + list(DATATYPES)

_DB_RE = re.compile(r"^DB(\d+)\.(?:DB([XBWD]))?(\d+)(?:\.(\d))?$", re.I)
_AREA_RE = re.compile(r"^([MEIAQ])([BWD])?(\d+)(?:\.(\d))?$", re.I)


@dataclass(frozen=True)
class S7Address:
    """Zerlegte absolute Adresse: Bereich, DB-Nummer, Byte und Bit."""

    area: str      # DB | M | I | Q
    db: int
    byte: int
    bit: int | None

    def key(self):
        """Adressen mit gleichem Schlüssel lassen sich zusammen lesen."""
        return (self.area, self.db)


def fix_mojibake(text: str) -> str:
    """Als Latin-1 gelesenes UTF-8 reparieren („FuÃ\x9fboden“ -> „Fußboden“), sonst unverändert.

    s7commplus ≤ 0.9.0 dekodiert Bausteinnamen ohne Null-Byte als Latin-1, die S7-1200 schickt dort aber
    UTF-8. Reines ASCII und echte Latin-1-Namen (kein gültiges UTF-8) bleiben, wie sie sind."""
    if not text or text.isascii():
        return text
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def fix_symbolic(address: str) -> str:
    """Symbolische Adresse normalisieren: Bausteinname (vor dem ersten Punkt) von Mojibake befreien.

    Nur der Bausteinname war betroffen; Membernamen kamen schon richtig (UTF-8) aus der Bibliothek."""
    a = (address or "").strip()
    if a.isascii() or is_absolute(a):
        return a
    head, dot, rest = a.partition(".")
    return fix_mojibake(head) + dot + rest


def is_absolute(address: str) -> bool:
    """Absolute Adresse (DB1.DBD4, M0.1)? Sonst ist es ein symbolischer Name."""
    a = address.strip().replace(" ", "")
    return bool(_DB_RE.match(a) or _AREA_RE.match(a))


def parse_address(address: str) -> S7Address:
    """Akzeptiert z. B. DB1.DBD4, DB1.DBX0.3, DB1.4, MW10, M0.1, E0.0/I0.0, A0.0/Q0.0."""
    a = address.strip().replace(" ", "")
    m = _DB_RE.match(a)
    if m:
        bit = int(m.group(4)) if m.group(4) is not None else None
        return S7Address("DB", int(m.group(1)), int(m.group(3)), bit)
    m = _AREA_RE.match(a)
    if m:
        area = {"E": "I", "A": "Q"}.get(m.group(1).upper(), m.group(1).upper())
        bit = int(m.group(4)) if m.group(4) is not None else None
        return S7Address(area, 0, int(m.group(3)), bit)
    raise ValueError(f"Ungültige Adresse: {address!r}")


def guess_type(address: str) -> str:
    """Datentyp aus der Adresse ableiten. Eine Vermutung: DBD wird als REAL gelesen, DBW als INT."""
    a = address.strip().upper()
    if re.search(r"\.DBX|^[MEIAQ]\d+\.\d$|\.\d+\.\d$", a):
        return "BOOL"
    if ".DBB" in a or re.match(r"^[MEIAQ]B", a):
        return "BYTE"
    if ".DBW" in a or re.match(r"^[MEIAQ]W", a):
        return "INT"
    if ".DBD" in a or re.match(r"^[MEIAQ]D", a):
        return "REAL"
    raise ValueError(f"Datentyp für {address!r} bitte angeben")


def size_of(dtype: str) -> int:
    return DATATYPES[dtype][0]


def decode(buf: bytes, offset: int, dtype: str, bit: int | None):
    """Wert aus dem gelesenen Puffer holen; S7 überträgt Big-Endian."""
    if dtype == "BOOL":
        return bool((buf[offset] >> (bit or 0)) & 1)
    if dtype == "CHAR":
        return chr(buf[offset])
    n, fmt = DATATYPES[dtype]
    return struct.unpack(fmt, bytes(buf[offset:offset + n]))[0]


def resolve(var: dict) -> tuple[S7Address, str]:
    """Adresse und Datentyp einer Variable, „auto“ wird aus der Adresse abgeleitet."""
    addr = parse_address(var["address"])
    dtype = (var.get("datatype") or "auto").upper()
    if dtype == "AUTO":
        dtype = guess_type(var["address"])
    if dtype not in DATATYPES:
        raise ValueError(f"Unbekannter Datentyp {dtype}")
    return addr, dtype


def connection_lost(e: Exception) -> bool:
    """Bedeutet der Fehler, dass die Verbindung zur SPS weg ist? Die Fehlerklassen von python-snap7 und s7commplus
    erben nicht von OSError, und beide Bibliotheken bringen eigene gleichen Namens mit, daher der Vergleich am Namen.
    Nach einem Timeout schließen beide die Sitzung, auch dann hilft nur neu verbinden."""
    return isinstance(e, OSError) or any(c.__name__ in ("S7ConnectionError", "S7TimeoutError") for c in type(e).__mro__)


def read_grouped(variables: list[dict], read_fn, max_span: int = 1024) -> dict:
    """Fasst Variablen je Bereich zu wenigen Blockzugriffen zusammen.
    read_fn(area, db, start, size) -> bytes

    Ist die Verbindung weg, wirft die Funktion ConnectionError, damit der Collector neu verbindet. Als Fehler je
    Variable bliebe die tote Verbindung sonst für immer stehen („Not connected“)."""
    results: dict = {}
    groups: dict = {}
    for v in variables:
        try:
            addr, dtype = resolve(v)
            groups.setdefault(addr.key(), []).append((v["id"], addr, dtype))
        except Exception as e:
            results[v["id"]] = e
    for (area, db), items in groups.items():
        items.sort(key=lambda x: x[1].byte)
        chunk: list = []
        start = end = 0
        def flush():
            """Gesammelten Bereich mit einer Anfrage lesen. Ein Fehler trifft nur die Variablen dieses
            Bereichs."""
            if not chunk:
                return
            try:
                buf = read_fn(area, db, start, end - start)
                for vid, addr, dtype in chunk:
                    results[vid] = decode(buf, addr.byte - start, dtype, addr.bit)
            except Exception as e:
                if connection_lost(e):
                    raise ConnectionError(f"Verbindung zur SPS verloren: {e}") from e
                for vid, *_ in chunk:
                    results[vid] = e
        for item in items:
            _, addr, dtype = item
            item_end = addr.byte + size_of(dtype)
            if chunk and item_end - start > max_span:
                flush()
                chunk = []
            if not chunk:
                start = addr.byte
                end = item_end
            end = max(end, item_end)
            chunk.append(item)
        flush()
    return results
