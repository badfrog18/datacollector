"""Simulator: liefert Testwerte ohne echtes Gerät. Praktisch zum Prüfen von WebUI und InfluxDB."""
from __future__ import annotations

import math
import random
import time

from .base import ConnectionPlugin, Field


class SimulatorPlugin(ConnectionPlugin):
    """Testwerte ohne Gerät: Sinus, Zufall, Zähler oder Bool."""

    type_id = "simulator"
    label = "Simulator (Testwerte)"
    description = "Erzeugt Sinus-, Zufalls- und Zählerwerte zum Testen."
    connection_fields = [Field("note", "Notiz")]
    variable_fields = [
        Field("signal", "Signal", "select", "sinus", options=["sinus", "zufall", "zaehler", "bool"]),
        Field("amplitude", "Amplitude", "number", 100),
    ]

    def connect(self):
        self._t0 = time.time()
        self._counter = 0

    def disconnect(self):
        pass

    def read(self, variables):
        self._counter += 1
        t = time.time() - self._t0
        out = {}
        for v in variables:
            a = float(v.get("amplitude") or 100)
            s = v.get("signal", "sinus")
            if s == "zufall":
                out[v["id"]] = random.uniform(0, a)
            elif s == "zaehler":
                out[v["id"]] = self._counter
            elif s == "bool":
                out[v["id"]] = (self._counter % 2) == 0
            else:
                out[v["id"]] = a * math.sin(t / 30)
        return out
