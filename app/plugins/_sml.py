"""Schlanker SML-Parser (Smart Message Language, FNN/BSI) für Stromzähler-Leseköpfe.

Erkennt Telegramme (Escape 1b1b1b1b 01010101 ... 1b1b1b1b 1a xx crc crc), prüft die
CRC-16/X-25, zerlegt die TL-codierten Daten und sucht darin die Listeneinträge
(objName, status, valTime, unit, scaler, value, signature).
"""
from __future__ import annotations

START = b"\x1b\x1b\x1b\x1b\x01\x01\x01\x01"
ESC = b"\x1b\x1b\x1b\x1b"

UNITS = {1: "a", 4: "d", 5: "h", 6: "min", 7: "s", 8: "°", 9: "°C", 13: "m³", 14: "m³", 15: "m³/h", 19: "l",
         27: "W", 28: "VA", 29: "var", 30: "Wh", 31: "VAh", 32: "varh", 33: "A", 35: "V", 44: "Hz", 54: "Ah"}


def _crc(data: bytes, init: int, xorout: int) -> int:
    """CRC-16 mit gespiegeltem Polynom 0x1021. Zähler nutzen zwei Varianten, daher Start- und Endwert als
    Parameter."""
    crc = init
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
    crc ^= xorout
    return ((crc & 0xFF) << 8) | (crc >> 8)  # SML überträgt die CRC Big-Endian (Bytes getauscht)


def crc16_x25(data: bytes) -> int:
    return _crc(data, 0xFFFF, 0xFFFF)


def crc16_kermit(data: bytes) -> int:
    """Manche Zähler (z. B. Holley DTZ541 mit älterer Firmware) rechnen die CRC falsch als Kermit."""
    return _crc(data, 0x0000, 0x0000)


MAX_SCALER = 18   # Zehnerpotenz eines Messwerts; echte Zähler liegen zwischen -4 und +3


class FrameError(ValueError):
    """Telegramm unvollständig oder Prüfsumme falsch; der Leser wartet auf das nächste."""

    pass


def _parse(buf: bytes, pos: int):
    """Ein TL-Objekt ab pos lesen -> (wert, neue_pos)."""
    tl = buf[pos]
    if tl == 0x00:  # Ende der Nachricht
        return _END, pos + 1
    typ = (tl >> 4) & 0x07
    length = tl & 0x0F
    n_tl = 1
    while buf[pos + n_tl - 1] & 0x80:
        nxt = buf[pos + n_tl]
        length = (length << 4) | (nxt & 0x0F)
        n_tl += 1
    pos += n_tl
    if typ == 0x7:  # Liste: length = Anzahl Elemente
        items = []
        for _ in range(length):
            val, pos = _parse(buf, pos)
            items.append(val)
        return items, pos
    size = length - n_tl
    if size < 0:
        raise FrameError("ungültige Länge")
    raw = buf[pos:pos + size]
    if len(raw) < size:
        raise FrameError("Telegramm zu kurz")
    pos += size
    if typ == 0x0:
        return (raw if size else None), pos
    if typ in (0x4, 0x5, 0x6) and not 1 <= size <= 8:   # Zahlen haben in SML höchstens 64 Bit
        raise FrameError("ungültige Zahlenlänge")
    if typ == 0x4:
        return bool(raw[0]), pos
    if typ == 0x5:
        return int.from_bytes(raw, "big", signed=True), pos
    if typ == 0x6:
        return int.from_bytes(raw, "big", signed=False), pos
    raise FrameError(f"unbekannter TL-Typ {typ}")


class _End:
    """Marke für „Ende der Nachricht“ im SML-Strom."""

    pass


_END = _End()


def unescape(body: bytes) -> bytes:
    """Verdoppelte Escape-Folge in den Nutzdaten wieder einfach machen."""
    return body.replace(ESC + ESC, ESC)


def parse_frame(frame: bytes) -> list:
    """frame = vollständiges Telegramm inkl. Start und Ende. Liefert Liste der Nachrichten-Bäume."""
    if not frame.startswith(START) or len(frame) < 16:
        raise FrameError("kein SML-Start")
    end = frame[-8:]
    if end[:5] != ESC + b"\x1a":
        raise FrameError("kein SML-Ende")
    crc = int.from_bytes(end[6:8], "big")
    k = crc16_kermit(frame[:-2])
    if crc not in (crc16_x25(frame[:-2]), k, ((k & 0xFF) << 8) | (k >> 8)):
        raise FrameError("CRC-Fehler")
    body = unescape(frame[8:-8])
    pad = end[5]
    if pad:
        body = body[:-pad] if pad <= len(body) else body
    msgs, pos = [], 0
    while pos < len(body):
        if body[pos] == 0x00:
            pos += 1
            continue
        val, pos = _parse(body, pos)
        if val is not _END:
            msgs.append(val)
    return msgs


def _entries(node, out):
    """Messwert-Einträge im Baum suchen: Listen mit 7 Elementen, die mit einer 6 Byte langen OBIS-Kennzahl
    beginnen."""
    if isinstance(node, list):
        if len(node) == 7 and isinstance(node[0], bytes) and len(node[0]) == 6 \
                and (node[3] is None or isinstance(node[3], int)) and (node[4] is None or isinstance(node[4], int)):
            out.append(node)
            return
        for n in node:
            _entries(n, out)


def obis_values(frame: bytes) -> dict:
    """{'1-0:1.8.0': (wert, einheit)} aus einem Telegramm."""
    out = {}
    entries = []
    for m in parse_frame(frame):
        _entries(m, entries)
    for name, _status, _t, unit, scaler, value, _sig in entries:
        if scaler is not None and not -MAX_SCALER <= scaler <= MAX_SCALER:
            continue   # 10 ** scaler rechnete sonst beliebig lange
        code = f"{name[0]}-{name[1]}:{name[2]}.{name[3]}.{name[4]}"
        if isinstance(value, list):
            v = str(value)
        elif isinstance(value, bool):
            v = int(value)
        elif isinstance(value, int):
            v = value * 10 ** scaler if scaler and scaler > 0 else (round(value / 10 ** -scaler, -scaler + 3) if scaler else value)
        elif isinstance(value, bytes):
            v = value.decode() if value and all(32 <= b < 127 for b in value) else value.hex()
        else:
            v = value
        out.setdefault(code, (v, UNITS.get(unit, "") if unit else ""))
    return out


class StreamReader:
    """Sammelt Bytes und liefert vollständige Telegramme."""

    def __init__(self):
        self.buf = b""

    def add(self, data: bytes):
        """Empfangene Bytes anhängen. Ohne erkennbares Telegramm wird der Puffer gekürzt, damit er nicht
        wächst."""
        self.buf += data
        if len(self.buf) > 65536:
            self.buf = self.buf[-8192:]

    def get_frame(self):
        """Nächstes vollständiges Telegramm oder None."""
        start = self.buf.find(START)
        if start < 0:
            self.buf = self.buf[-7:]
            return None
        self.buf = self.buf[start:]
        # Ende suchen: ESC + 0x1a, dabei escapte ESC-Folgen (ESC ESC) überspringen; ESC steht 4-Byte-ausgerichtet
        i = 8
        while i + 8 <= len(self.buf):
            if self.buf[i:i + 4] == ESC:
                nxt = self.buf[i + 4:i + 5]
                if nxt == b"\x1a":
                    frame = self.buf[:i + 8]
                    self.buf = self.buf[i + 8:]
                    return frame
                if self.buf[i + 4:i + 8] == ESC:
                    i += 8
                    continue
                if self.buf[i + 4:i + 8] == b"\x01\x01\x01\x01":  # neuer Start ohne Ende -> verwerfen
                    self.buf = self.buf[i:]
                    i = 8
                    continue
            i += 4
        return None
