"""Testdaten für den Emulator-Test der Android-App (GitHub Action android.yml).

Legt in COLLECTOR_DB einen Admin, eine Simulator-Verbindung mit 4 Variablen, ein freigegebenes Dashboard
und ein Lese-Token an und gibt das Token aus. Nur für CI, nicht für echte Installationen.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app import apitokens, auth, store  # noqa: E402
from app import dashboard as dash  # noqa: E402

assert os.environ.get("COLLECTOR_DB"), "COLLECTOR_DB setzen"
uid = auth.create_user({"username": "admin", "pw_hash": auth.hash_pw("ci-nur-test-123"), "role": "admin"})
cid = store.create_connection({"name": "Haus", "type": "simulator", "enabled": True, "interval_s": 2,
                               "measurement": "", "tags": {}, "params": {}})
tiles = []
for name, sig, amp, unit, kind in [("PV-Leistung", "sinus", 8000, "W", "value"), ("Zisterne", "zufall", 100, "%", "gauge"),
                                   ("Zähler", "zaehler", 1, "kWh", "value"), ("Pumpe", "bool", 1, "", "value")]:
    store.create_variable(cid, {"name": name, "params": {"signal": sig, "amplitude": amp}, "unit": unit})
    tiles.append({"kind": kind, "c": "Haus", "f": name})
d = dash.upsert(dash.clean({"name": "Übersicht", "shared": True, "tiles": tiles}, set(), set(dash.var_index())))
tok, _ = apitokens.create(uid, "CI-Emulator", "read", 1)
print(tok)
