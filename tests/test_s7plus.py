"""S7CommPlus: Umlaute in Bausteinnamen, Programmänderung, Rohbytes, Adressprüfung (ohne echte SPS)."""
import types


from app import store
from app.plugins import _s7common as s7c
from app.plugins import s7plus

MOJI = "Mischer Fu\u00c3\u009fbodenheizung1_DB"     # so kam „Fußboden“ aus s7commplus 0.9.0
GOOD = "Mischer Fußbodenheizung1_DB"


def test_fix_mojibake():
    assert s7c.fix_mojibake(MOJI) == GOOD
    assert s7c.fix_mojibake(GOOD) == GOOD                   # schon richtig: unverändert
    assert s7c.fix_mojibake("PV_Daten") == "PV_Daten"
    assert s7c.fix_mojibake("Kühler\u00e4") == "Kühler\u00e4"  # echtes Latin-1, kein gültiges UTF-8
    for name in ("Zähler_Öl_Größe_€", "äöüß€ÄÖÜ"):
        assert s7c.fix_mojibake(name.encode("utf-8").decode("latin-1")) == name


def test_fix_symbolic_only_block_name():
    assert s7c.fix_symbolic(MOJI + ".VL_Soll") == GOOD + ".VL_Soll"
    # Membernamen kamen schon richtig, dürfen den Fix des Bausteinnamens nicht verhindern
    assert s7c.fix_symbolic(MOJI + ".Rücklauf") == GOOD + ".Rücklauf"
    assert s7c.fix_symbolic(" DB1.DBD0 ") == "DB1.DBD0"
    assert s7c.fix_symbolic(GOOD + ".x") == GOOD + ".x"


def test_client_class_fixes_block_names(monkeypatch):
    from s7commplus import Client
    from s7commplus.client import ProgramObject
    blocks = [ProgramObject(rid=0x8A0E0006, class_id=0, name=MOJI), ProgramObject(rid=0x8A0E0001, class_id=0, name="Daten")]
    monkeypatch.setattr(Client, "list_datablocks", lambda self: list(blocks))
    c = s7plus._client_class()()
    assert [b.name for b in c.list_datablocks()] == [GOOD, "Daten"]
    assert c.list_datablocks()[1] is blocks[1]


class FakeTag:
    def __init__(self, name, softdatatype="INT"):
        self.name = name
        self.softdatatype = types.SimpleNamespace(name=softdatatype)


class FakeClient:
    connected = True

    def __init__(self, values, names):
        self.values, self.checks, self.changed = values, 0, False
        self._symbol_catalog = [FakeTag(n) for n in names]

    def refresh_caches_if_program_changed(self):
        self.checks += 1
        return self.changed

    def refresh_tag_catalog(self):
        return self._symbol_catalog

    def resolve_tag(self, name):
        return next(t for t in self._symbol_catalog if t.name == name)

    def read_values(self, names):
        for n in names:
            if n not in self.values:
                raise KeyError(f"Unknown symbolic tag: {n!r}")
        return [self.values[n] for n in names]

    def read_value(self, name):
        return self.read_values([name])[0]


def _plugin(fc, **params):
    p = s7plus.S7PlusPlugin({"host": "10.0.0.1", **params})
    p.client = fc
    return p


def test_read_normalizes_old_address_and_flags_raw_bytes():
    fc = FakeClient({GOOD + ".VL_Soll": 28.29, GOOD + ".zustand": b"\x00\x00\x00\x00"},
                    [GOOD + ".VL_Soll", GOOD + ".zustand", GOOD + ".Zustand"])
    p = _plugin(fc)
    r = p.read([{"id": 1, "address": MOJI + ".VL_Soll"}, {"id": 2, "address": GOOD + ".zustand"}])
    assert r[1] == 28.29
    assert isinstance(r[2], ValueError) and "4 Byte" in str(r[2])


def test_read_unknown_case_hint():
    fc = FakeClient({GOOD + ".Zustand": 3}, [GOOD + ".Zustand"])
    p = _plugin(fc)
    r = p.read([{"id": 1, "address": GOOD + ".Zustand"}, {"id": 2, "address": GOOD + ".ZUSTAND"}])
    assert r[1] == 3
    assert isinstance(r[2], KeyError) and "Groß-/Kleinschreibung" in str(r[2])


def test_program_check_interval(monkeypatch):
    fc = FakeClient({"D.x": 1}, ["D.x"])
    p = _plugin(fc, program_check_s=30)
    t = [1000.0]
    monkeypatch.setattr(s7plus.time, "monotonic", lambda: t[0])
    p._last_check = 1000.0
    p.read([{"id": 1, "address": "D.x"}])
    assert fc.checks == 0
    t[0] += 31
    fc.changed = True
    p.read([{"id": 1, "address": "D.x"}])
    assert fc.checks == 1
    p.read([{"id": 1, "address": "D.x"}])     # gleich danach: nicht schon wieder
    assert fc.checks == 1
    # nur absolute Adressen: keine Prüfung nötig
    t[0] += 100
    monkeypatch.setattr(s7c, "read_grouped", lambda vs, fn: {v["id"]: 0 for v in vs})
    p.read([{"id": 2, "address": "DB1.DBW0"}])
    assert fc.checks == 1
    # 0 = aus
    p0 = _plugin(fc, program_check_s=0)
    t[0] += 1000
    p0.read([{"id": 1, "address": "D.x"}])
    assert fc.checks == 1


def test_check_variables():
    fc = FakeClient({}, [GOOD + ".VL_Soll", GOOD + ".s.a", "D.Zustand"])
    p = _plugin(fc)
    bad = p.check_variables([{"address": MOJI + ".VL_Soll"}, {"address": GOOD + ".s"}, {"address": "DB1.DBD0"},
                             {"address": "D.zustand"}, {"address": "Mischer FuÃbodenheizung1_DB.VL_Soll"}])
    assert set(bad) == {3, 4}
    assert "D.Zustand" in bad[3]
    assert "Umlaute" in bad[4]


def test_store_migrates_mojibake_addresses(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "c.db"))
    monkeypatch.setattr(store, "_db", None)
    cid = store.create_connection({"name": "SPS", "type": "s7plus", "enabled": False, "interval_s": 1,
                                   "measurement": "", "tags": {}, "params": {"host": "x"}})
    other = store.create_connection({"name": "MQ", "type": "mqtt", "enabled": False, "interval_s": 1,
                                     "measurement": "", "tags": {}, "params": {"host": "x"}})
    v1 = store.create_variable(cid, {"name": "a", "params": {"address": MOJI + ".VL_Soll"}})
    v2 = store.create_variable(other, {"name": "b", "params": {"address": MOJI}})
    v3 = store.create_variable(cid, {"name": "c", "params": {"address": MOJI + ".x"}})
    store.db().execute("UPDATE variables SET params='[1]' WHERE id=?", (v3,))   # beschädigt: Start darf nicht scheitern
    store.db().execute("DELETE FROM settings WHERE key='migrated_s7_umlaut'")   # = DB aus v0.27
    store.db().commit()
    store.reopen()
    assert store.get_variable(v1)["params"]["address"] == GOOD + ".VL_Soll"
    assert store.get_variable(v2)["params"]["address"] == MOJI       # nur S7CommPlus
    assert store.get_setting("migrated_s7_umlaut") == 1
    # einmalig: später gespeicherte Altadressen bleiben (das Plugin normalisiert sie beim Lesen)
    store.update_variable(v1, {"params": {"address": MOJI + ".VL_Soll"}})
    store.reopen()
    assert store.get_variable(v1)["params"]["address"] == MOJI + ".VL_Soll"
    # Löschen nimmt den gesicherten Zustand mit
    store.set_setting(f"formula_state:{v1}", {"x": 1})
    store.set_setting(f"meter_state:{v2}", {"x": 1})
    store.delete_variable(v1)
    store.delete_connection(other)
    assert store.get_setting(f"formula_state:{v1}") is None and store.get_setting(f"meter_state:{v2}") is None
    store._db.close()
    store._db = None
