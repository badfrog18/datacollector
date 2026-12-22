"""Windows-Dienst: Start trotz gestörtem Ereignisprotokoll, Fehler landen in der Logdatei (ohne Windows, mit Attrappen)."""
import logging
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import win_main, win_service  # noqa: E402


@pytest.fixture()
def service(monkeypatch, tmp_path):
    """Dienst-Objekt mit nachgebauten pywin32-Modulen; LogInfoMsg schlägt immer fehl."""
    def broken(text):
        raise OSError("Ereignisprotokoll gestört")

    class Framework:
        def __init__(self, args):
            pass
    monkeypatch.setitem(sys.modules, "servicemanager", types.SimpleNamespace(LogInfoMsg=broken))
    monkeypatch.setitem(sys.modules, "win32service", types.SimpleNamespace())
    monkeypatch.setitem(sys.modules, "win32serviceutil", types.SimpleNamespace(ServiceFramework=Framework))
    monkeypatch.setitem(sys.modules, "win32event", types.SimpleNamespace(
        CreateEvent=lambda *a: 1, WaitForSingleObject=lambda *a: 0, INFINITE=-1))
    monkeypatch.setattr(win_service, "service_data_dir", lambda: str(tmp_path))
    monkeypatch.setattr(win_main, "setup_env_and_logging", lambda d: None)
    monkeypatch.setattr(win_main, "wait_ready", lambda *a: False)
    monkeypatch.setenv("DC_RUNTIME", "")
    return win_service._service_class()([])


def test_start_trotz_gestoertem_ereignisprotokoll(service, monkeypatch, caplog):
    started = []
    thread = types.SimpleNamespace(join=lambda t: None)
    monkeypatch.setattr(win_main, "run_server", lambda port, host: (started.append(port), thread))
    with caplog.at_level(logging.WARNING):
        service.SvcDoRun()
    assert started == [win_service.DEFAULT_PORT]
    assert "Ereignisprotokoll nicht erreichbar" in caplog.text


def test_startfehler_steht_im_log_und_wird_gemeldet(service, monkeypatch, caplog):
    def fail(port, host):
        raise RuntimeError("kaputt")
    monkeypatch.setattr(win_main, "run_server", fail)
    with pytest.raises(RuntimeError):   # Windows muss den Fehler sehen, sonst gibt es keinen Neustart
        service.SvcDoRun()
    assert "Dienst mit Fehler beendet" in caplog.text and "kaputt" in caplog.text
