"""Siemens S7 klassisch über S7comm (PUT/GET), Bibliothek python-snap7.

Fallback, falls S7CommPlus mit einer CPU nicht klappt. Voraussetzungen in TIA:
'Zugriff über PUT/GET erlauben' aktiv, Datenbausteine NICHT optimiert, absolute Adressen.
"""
from __future__ import annotations

from .base import ConnectionPlugin, Field
from . import _s7common as s7c


class S7PutGetPlugin(ConnectionPlugin):
    """S7-300/400 und ältere über PUT/GET. Nur absolute Adressen, bei S7-1200/1500 nur nicht optimierte
    Bausteine."""

    type_id = "s7putget"
    label = "Siemens S7 (PUT/GET, klassisch)"
    description = ("S7-300/400/1200/1500 über S7comm. In TIA 'PUT/GET erlauben' und "
                   "nicht-optimierte DBs nötig. Nur absolute Adressen.")
    connection_fields = [
        Field("host", "IP-Adresse der SPS", required=True),
        Field("rack", "Rack", "number", 0),
        Field("slot", "Slot", "number", 1, help="S7-1200/1500: 1 (bzw. 0), S7-300: 2"),
        Field("port", "Port", "number", 102),
    ]
    variable_fields = [
        Field("address", "Adresse", required=True, help="z. B. DB1.DBD0, DB1.DBX4.0, MW10, E0.0"),
        Field("datatype", "Datentyp", "select", "auto", options=s7c.DATATYPE_NAMES),
    ]

    def __init__(self, params):
        super().__init__(params)
        self.client = None

    def connect(self):
        from s7 import Client
        p = self.params
        c = Client()
        c.connect(p["host"], int(p.get("rack") or 0), int(p.get("slot") if p.get("slot") not in (None, "") else 1),
                  int(p.get("port") or 102))
        self.client = c

    def disconnect(self):
        if self.client is not None:
            try:
                self.client.disconnect()
            except Exception:
                pass
            self.client = None

    def _read(self, area, db, start, size):
        """Bytes aus einem Speicherbereich lesen."""
        from s7 import Area
        a = {"DB": Area.DB, "M": Area.MK, "I": Area.PE, "Q": Area.PA}[area]
        return self.client.read_area(a, db, start, size)

    def read(self, variables):
        """Nahe Adressen zusammen lesen, höchstens 200 Byte je Anfrage, damit sie in ein Telegramm passen."""
        return s7c.read_grouped(variables, self._read, max_span=200)
