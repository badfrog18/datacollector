"""S7: Nach einem Verbindungsabbruch muss das Plugin ConnectionError werfen, sonst verbindet der Worker nie neu."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.plugins import _s7common as s7c  # noqa: E402
from app.plugins import s7plus, s7putget  # noqa: E402

pytest.importorskip("s7commplus")
pytest.importorskip("snap7")
from s7commplus import error as plus_err  # noqa: E402
from s7commplus.server import S7CommPlusServer  # noqa: E402
from snap7 import error as snap_err  # noqa: E402

LOST = [snap_err.S7ConnectionError("Not connected"), snap_err.S7TimeoutError("Receive timeout"),
        plus_err.S7NotConnectedError("Not connected"), plus_err.S7TimeoutError("Receive timeout"), ConnectionResetError()]


@pytest.mark.parametrize("err", LOST, ids=lambda e: f"{type(e).__module__}.{type(e).__name__}")
def test_read_grouped_raises_when_connection_is_lost(err):
    def read_fn(*_):
        raise err
    # eine ungültige Adresse daneben darf das Neuverbinden nicht verhindern
    with pytest.raises(ConnectionError):
        s7c.read_grouped([{"id": 1, "address": "DB1.DBD0"}, {"id": 2, "address": "quatsch"}], read_fn)


def test_bad_address_stays_a_variable_error():
    def read_fn(area, db, start, size):
        if db == 9:
            raise snap_err.S7ProtocolError("Object does not exist")
        return bytes(size)
    r = s7c.read_grouped([{"id": 1, "address": "DB1.DBD0", "datatype": "DINT"}, {"id": 2, "address": "DB9.DBD0"}], read_fn)
    assert r[1] == 0 and isinstance(r[2], snap_err.S7ProtocolError)


def test_putget_raises_when_not_connected():
    class Dead:
        def read_area(self, *_):
            raise snap_err.S7ConnectionError("Not connected")
    p = s7putget.S7PutGetPlugin({"host": "127.0.0.1"})
    p.client = Dead()
    with pytest.raises(ConnectionError):
        p.read([{"id": 1, "address": "DB1.DBD0"}])


@pytest.mark.parametrize("address", ["DB1.Zaehler", "DB1.DBD0"], ids=["symbolisch", "absolut"])
def test_s7commplus_server_gone_and_back(tmp_path, monkeypatch, address):
    """Gegen den Testserver der Bibliothek: Server weg -> ConnectionError, Server wieder da -> Lesen geht."""
    from app import store
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)

    def serve(port):
        s = S7CommPlusServer()
        s.register_db(1, {"Zaehler": ("DInt", 0)}, size=4).write(0, (42).to_bytes(4, "big"))
        s.start("127.0.0.1", port)
        return s
    srv = serve(0)
    port = srv.port
    p = s7plus.S7PlusPlugin({"host": "127.0.0.1", "port": port, "tls": "aus", "timeout": 1})
    var = [{"id": 1, "address": address, "datatype": "DINT"}]
    try:
        p.connect()
        assert p.read(var) == {1: 42}
        srv.stop()
        with pytest.raises(ConnectionError):
            for _ in range(3):   # der Testserver beantwortet nach stop() noch eine Anfrage
                p.read(var)
        p.disconnect()
        srv = serve(port)
        p.connect()
        assert p.read(var) == {1: 42}
    finally:
        p.disconnect()
        srv.stop()
        if store._db is not None:
            store._db.close()
        store._db = None
