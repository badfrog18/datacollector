"""Modbus RTU über RS485 (USB-Adapter) oder über ein RTU-über-TCP-Gateway.

Mehrere Verbindungen auf demselben Anschluss teilen sich einen Client und
wechseln sich über eine Sperre ab, damit sich die Anfragen auf dem Bus nicht überlagern.
"""
from __future__ import annotations

import threading

from .base import Field, serial_device
from .modbus_tcp import BASE_FIELD, ORDER_FIELD, TEMPLATE_FIELD, _ModbusBase

SERIAL, GATEWAY = "Seriell (RS485-Adapter)", "RTU über TCP (Gateway)"
PARITY = {"keine (N)": "N", "gerade (E)": "E", "ungerade (O)": "O"}

_BUS: dict[str, dict] = {}
_BUS_LOCK = threading.Lock()


class ModbusRtuPlugin(_ModbusBase):
    """Modbus RTU. Mehrere Verbindungen am selben Bus teilen sich Schnittstelle und Sperre, denn auf RS485
    darf immer nur einer fragen."""

    type_id = "modbus_rtu"
    label = "Modbus RTU (RS485)"
    description = ("Zähler, Wärmepumpen, Wechselrichter usw. am RS485-Bus – über einen USB-RS485-Adapter "
                   "oder ein Modbus-RTU-über-TCP-Gateway. Mehrere Geräte am Bus: Unit-ID pro Variable setzen.")
    connection_fields = [
        Field("mode", "Anschluss", "select", SERIAL, options=[SERIAL, GATEWAY]),
        Field("serial_port", "Schnittstelle", help="Linux/Docker: /dev/ttyUSB0 (Gerät an den Container durchreichen), "
                                                   "Windows: COM3"),
        Field("host", "Gateway-IP (nur RTU über TCP)"),
        Field("port", "Gateway-Port", "number", 502),
        Field("baudrate", "Baudrate", "select", "9600", options=["1200", "2400", "4800", "9600", "19200", "38400", "57600", "115200"]),
        Field("parity", "Parität", "select", "keine (N)", options=list(PARITY)),
        Field("stopbits", "Stoppbits", "select", "1", options=["1", "2"]),
        Field("unit_id", "Unit-ID / Slave-ID", "number", 1),
        TEMPLATE_FIELD,
        ORDER_FIELD,
        BASE_FIELD,
        Field("timeout", "Timeout (s)", "number", 1),
    ]

    def _key(self):
        """Kennung des Busses: Schnittstelle oder Gateway-Adresse."""
        p = self.params
        if p.get("mode") == GATEWAY:
            if not (p.get("host") or "").strip():
                raise ValueError("Gateway-IP fehlt")
            return f"tcp://{p['host'].strip()}:{int(p.get('port') or 502)}"
        if not (p.get("serial_port") or "").strip():
            raise ValueError("Schnittstelle fehlt (z. B. /dev/ttyUSB0 oder COM3)")
        return serial_device(p["serial_port"])

    def _make_client(self):
        from pymodbus import FramerType
        from pymodbus.client import ModbusSerialClient, ModbusTcpClient
        p = self.params
        timeout = float(p.get("timeout") or 1)
        if p.get("mode") == GATEWAY:
            return ModbusTcpClient(p["host"].strip(), port=int(p.get("port") or 502), framer=FramerType.RTU,
                                   timeout=timeout, retries=1, reconnect_delay=0)
        return ModbusSerialClient(serial_device(p["serial_port"]), framer=FramerType.RTU,
                                  baudrate=int(p.get("baudrate") or 9600), bytesize=8,
                                  parity=PARITY.get(p.get("parity") or "keine (N)", "N"),
                                  stopbits=int(p.get("stopbits") or 1), timeout=timeout, retries=1, reconnect_delay=0)

    def endpoint(self):
        if (self.params.get("mode") or SERIAL) == SERIAL:
            return {"serial": serial_device(self.params.get("serial_port"))}
        return super().endpoint()

    def connect(self):
        """Bus beim ersten Benutzer öffnen und mitzählen, wer ihn verwendet."""
        key = self._key()
        with _BUS_LOCK:
            bus = _BUS.get(key)
            if bus is None:
                client = self._make_client()
                if not client.connect():
                    raise ConnectionError(f"Modbus RTU: {key} kann nicht geöffnet werden")
                bus = _BUS[key] = {"client": client, "refs": 0, "lock": threading.Lock()}
            elif not bus["client"].connected and not bus["client"].connect():
                raise ConnectionError(f"Modbus RTU: {key} kann nicht geöffnet werden")
            bus["refs"] += 1
            self.client, self.lock, self._bus_key = bus["client"], bus["lock"], key

    def disconnect(self):
        """Abmelden; der letzte Benutzer schließt den Bus."""
        key = getattr(self, "_bus_key", None)
        if key is None:
            return
        with _BUS_LOCK:
            bus = _BUS.get(key)
            if bus:
                bus["refs"] -= 1
                if bus["refs"] <= 0:
                    try:
                        bus["client"].close()
                    except Exception:
                        pass
                    _BUS.pop(key, None)
        self.client, self._bus_key = None, None
