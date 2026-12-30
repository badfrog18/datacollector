"""Windows-Dienst für den Datencollector (für Windows Server / Dauerbetrieb ohne Anmeldung).

Datencollector.exe --service-install [--port 8091] [--host 127.0.0.1]   (als Administrator)
Datencollector.exe --service-remove
Datencollector.exe --service-status

Der Dienst läuft als LocalSystem, startet automatisch mit Windows und wird bei
Absturz neu gestartet. Daten: %ProgramData%\\Datencollector. Das normale Programmfenster
erkennt den laufenden Dienst und verbindet sich nur noch zur Bedienung.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading

SERVICE_NAME = "Datencollector"
DISPLAY_NAME = "Datencollector"
DESCRIPTION = "Liest Gerätedaten (S7, Modbus, MQTT, OPC UA, SQL) und schreibt sie in Datenbanken."
DEFAULT_PORT = 8091


def service_data_dir() -> str:
    """Datenordner des Dienstes unter ProgramData, unabhängig vom angemeldeten Benutzer."""
    d = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "Datencollector")
    os.makedirs(d, exist_ok=True)
    return d


def is_admin() -> bool:
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def run_elevated(args: list[str]) -> bool:
    """Startet diese EXE mit Administratorrechten (UAC-Abfrage) und wartet nicht."""
    import ctypes
    params = " ".join(f'"{a}"' for a in args)
    exe = sys.executable
    if not getattr(sys, "frozen", False):
        params = f'-m app.win_main {params}'
    return ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1) > 32


def _event_log(text: str):
    """Meldung ins Windows-Ereignisprotokoll. Klappt das nicht, läuft der Dienst trotzdem weiter:
    Eine reine Info-Meldung darf den Start nicht verhindern."""
    try:
        import servicemanager
        servicemanager.LogInfoMsg(text)
    except Exception:
        logging.warning("Ereignisprotokoll nicht erreichbar (Meldung: %s)", text, exc_info=True)


def _service_class():
    """Dienstklasse erst hier bauen, weil es pywin32 nur unter Windows gibt."""
    import win32event
    import win32service
    import win32serviceutil

    class DatacollectorService(win32serviceutil.ServiceFramework):
        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = DISPLAY_NAME
        _svc_description_ = DESCRIPTION

        def __init__(self, args):
            super().__init__(args)
            self.stop_event = win32event.CreateEvent(None, 0, 0, None)
            self.server = None

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            if self.server:
                self.server.should_exit = True
            if getattr(self, "net", None):
                self.net.should_exit = True
            win32event.SetEvent(self.stop_event)

        def SvcDoRun(self):
            os.environ["DC_RUNTIME"] = "windows-service"   # Update-Funktion: Neustart über den Dienst
            from app import win_main
            # Logdatei zuerst, damit alles Weitere dort steht und nicht nur im Ereignisprotokoll
            win_main.setup_env_and_logging(service_data_dir())
            _event_log(f"{SERVICE_NAME} startet")
            try:
                self._run(win_main)
            except Exception:
                logging.exception("Dienst mit Fehler beendet")
                raise   # Windows meldet den Fehler und startet den Dienst neu (siehe install)
            _event_log(f"{SERVICE_NAME} gestoppt")

        def _run(self, win_main):
            """Server starten und warten, bis Windows den Dienst stoppt."""
            port, host = _args_from_cmdline()
            self.server, thread = win_main.run_server(port, host)
            if win_main.wait_ready(f"http://127.0.0.1:{port}", 60):
                self.net = win_main.start_network_server(port, host)
            win32event.WaitForSingleObject(self.stop_event, win32event.INFINITE)
            thread.join(15)

    return DatacollectorService


def _args_from_cmdline(a=None):
    """Port und Adresse, mit denen der Dienst eingerichtet wurde."""
    port, host = DEFAULT_PORT, "127.0.0.1"
    a = sys.argv if a is None else a
    if "--port" in a:
        port = int(a[a.index("--port") + 1])
    if "--host" in a:
        host = a[a.index("--host") + 1]
    return port, host


def run_as_service():
    """Wird vom Dienststeuerungs-Manager aufgerufen (Argument --service-run)."""
    import servicemanager
    servicemanager.Initialize()
    servicemanager.PrepareToHostSingle(_service_class())
    servicemanager.StartServiceCtrlDispatcher()


def _grant_logon_as_service(account: str):
    """Recht 'Als Dienst anmelden' (SeServiceLogonRight) für das Konto setzen."""
    import win32security
    sid = win32security.LookupAccountName(None, account)[0]
    policy = win32security.LsaOpenPolicy(None, win32security.POLICY_ALL_ACCESS)
    try:
        win32security.LsaAddAccountRights(policy, sid, ["SeServiceLogonRight"])
    finally:
        win32security.LsaClose(policy)


def _grant_folder(account: str, folder: str):
    """Dem Dienstkonto Schreibrechte auf den Ordner geben."""
    subprocess.run(["icacls", folder, "/grant", f"{account}:(OI)(CI)M", "/T", "/Q"], capture_output=True)


def _lock_down_folder(folder: str):
    """Datenordner enthält Passwörter: nur SYSTEM und Administratoren (Vererbung von ProgramData entfernen,
    sonst dürfen alle lokalen Benutzer lesen). SIDs statt Namen, damit es auch auf deutschem Windows klappt.

    Anlegen darf den Ordner unter ProgramData jeder Benutzer, er wäre dann Besitzer und könnte sich eigene Rechte geben.
    Deshalb Besitzer auf Administratoren setzen und fremde Rechte entfernen: erst am Ordner selbst, danach erben die Dateien.
    /L: Verknüpfungen nicht folgen."""
    if os.path.islink(folder) or os.path.isjunction(folder):
        raise RuntimeError(f"{folder} ist eine Verknüpfung – bitte entfernen und erneut installieren")
    subprocess.run(["icacls", folder, "/setowner", "*S-1-5-32-544", "/T", "/C", "/L", "/Q"], capture_output=True)
    subprocess.run(["icacls", folder, "/reset", "/Q"], capture_output=True)
    r = subprocess.run(["icacls", folder, "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F",
                        "*S-1-5-32-544:(OI)(CI)F", "/Q"], capture_output=True)
    if r.returncode == 0 and os.listdir(folder):
        r = subprocess.run(["icacls", os.path.join(folder, "*"), "/reset", "/T", "/L", "/Q"], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("Rechte für den Datenordner konnten nicht gesetzt werden: "
                           + (r.stdout or r.stderr or b"").decode("cp850", "replace").strip())


def _check_owner(folder: str):
    """Vor der ersten Installation: Liegen im Datenordner schon Dateien und gehört er einem anderen Benutzer, könnte der
    eine eigene Konfiguration mit eigenem Admin untergeschoben haben."""
    import win32api
    import win32security as ws
    if not os.listdir(folder):
        return
    own = ws.GetNamedSecurityInfo(folder, ws.SE_FILE_OBJECT, ws.OWNER_SECURITY_INFORMATION).GetSecurityDescriptorOwner()
    me = ws.GetTokenInformation(ws.OpenProcessToken(win32api.GetCurrentProcess(), ws.TOKEN_QUERY), ws.TokenUser)[0]
    if ws.ConvertSidToStringSid(own) not in ("S-1-5-18", "S-1-5-32-544", ws.ConvertSidToStringSid(me)):
        raise RuntimeError(f"Der Ordner {folder} gehört einem anderen Benutzer und ist nicht leer. Inhalt prüfen, den Ordner "
                           "umbenennen oder löschen und erneut installieren")


def prepare_data_dir() -> str:
    """Datenordner anlegen und absichern, bevor Zugangsdaten hineinkopiert werden."""
    d = service_data_dir()
    if status() is None:
        _check_owner(d)
    _lock_down_folder(d)
    return d


def installed_port() -> tuple[int, str]:
    """Port und Adresse, mit denen der Dienst eingerichtet wurde (aus seiner Befehlszeile)."""
    try:
        import win32service as w
        scm = w.OpenSCManager(None, None, w.SC_MANAGER_CONNECT)
        try:
            h = w.OpenService(scm, SERVICE_NAME, w.SERVICE_QUERY_CONFIG)
            try:
                return _args_from_cmdline(str(w.QueryServiceConfig(h)[3]).split())
            finally:
                w.CloseServiceHandle(h)
        finally:
            w.CloseServiceHandle(scm)
    except Exception:
        return DEFAULT_PORT, "127.0.0.1"


def program_dir() -> str:
    """Installationsordner der EXE. Nur Administratoren dürfen dort schreiben, sonst könnte jeder Benutzer
    den Dienst austauschen."""
    return os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Datencollector")


def _install_exe() -> str:
    """Die EXE nach %ProgramFiles%\\Datencollector kopieren und den Dienst von dort starten.
    Dort dürfen normale Benutzer nichts ändern – sonst könnte jemand die EXE austauschen und bekäme beim
    nächsten Dienststart SYSTEM-Rechte."""
    import shutil
    src = os.path.abspath(sys.executable)
    d = program_dir()
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, "Datencollector.exe")
    if os.path.normcase(src) != os.path.normcase(dst):
        shutil.copy2(src, dst)
    return dst


def install(port: int = DEFAULT_PORT, host: str = "127.0.0.1", user: str | None = None,
            password: str | None = None) -> str:
    """Dienst einrichten; ein vorhandener wird vorher entfernt."""
    import win32service
    import win32serviceutil
    cls = _service_class()
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Dienst-Installation nur mit der fertigen Datencollector.exe")
    try:
        win32serviceutil.StopService(SERVICE_NAME)
    except Exception:
        pass
    try:
        win32serviceutil.RemoveService(SERVICE_NAME)
    except Exception:
        pass
    exe = _install_exe()
    _lock_down_folder(service_data_dir())
    if user:
        # Domänenkonto (DOMÄNE\\konto), lokales Konto (.\\konto) oder gMSA (DOMÄNE\\gmsa$ ohne Passwort)
        _grant_logon_as_service(user)
        _grant_folder(user, service_data_dir())
    win32serviceutil.InstallService(
        f"{cls.__module__}.{cls.__name__}", SERVICE_NAME, DISPLAY_NAME,
        startType=win32service.SERVICE_AUTO_START, exeName=exe,
        exeArgs=f"--service-run --port {port} --host {host}", description=DESCRIPTION,
        userName=user or None, password=(password or None) if user else None)
    # bei Absturz nach 5 s / 5 s / 30 s neu starten
    subprocess.run(["sc.exe", "failure", SERVICE_NAME, "reset=", "86400",
                    "actions=", "restart/5000/restart/5000/restart/30000"], capture_output=True)
    # Ohne dieses Flag startet Windows nur nach einem Absturz neu, nicht wenn sich der Dienst mit Fehler beendet
    subprocess.run(["sc.exe", "failureflag", SERVICE_NAME, "1"], capture_output=True)
    win32serviceutil.StartService(SERVICE_NAME)
    return (f"Dienst '{SERVICE_NAME}' installiert und gestartet (Port {port}, {host}, "
            f"Konto: {user or 'LocalSystem'}).\nProgramm: {exe}")


def remove() -> str:
    """Dienst entfernen, die Daten bleiben."""
    import win32serviceutil
    try:
        win32serviceutil.StopService(SERVICE_NAME)
    except Exception:
        pass
    win32serviceutil.RemoveService(SERVICE_NAME)
    return f"Dienst '{SERVICE_NAME}' entfernt. Daten in {service_data_dir()} bleiben erhalten."


def status() -> str | None:
    """'running', 'stopped', ... oder None wenn nicht installiert."""
    try:
        import win32service
        import win32serviceutil
        st = win32serviceutil.QueryServiceStatus(SERVICE_NAME)[1]
        return {win32service.SERVICE_RUNNING: "running", win32service.SERVICE_STOPPED: "stopped",
                win32service.SERVICE_START_PENDING: "starting",
                win32service.SERVICE_STOP_PENDING: "stopping"}.get(st, str(st))
    except Exception:
        return None
