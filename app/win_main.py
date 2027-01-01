"""Windows-Programm ohne Docker: eigenes App-Fenster + Tray-Symbol.

- Die Oberfläche läuft in einem eigenen Windows-Fenster (Edge WebView2, in Windows 11 enthalten),
  kein Browser. Der interne Server lauscht nur auf 127.0.0.1, ist also von außen nicht erreichbar.
- Fenster schließen = in den Infobereich (Tray) minimieren, das Sammeln läuft weiter.
  Beenden über das Tray-Menü.
- Daten liegen in %LOCALAPPDATA%\\Datencollector (collector.db, Log)
- --minimized: im Tray starten (für Autostart)
- --no-window: ohne Fenster/Tray, nur Collector (z. B. als Dienst über NSSM)
- --selftest: startet kurz, prüft die API, beendet sich (für CI)
"""
from __future__ import annotations

import argparse
import logging
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request

APP_NAME = "Datencollector"


def data_dir() -> str:
    """Datenordner des Benutzers (%LOCALAPPDATA%)."""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, APP_NAME)
    os.makedirs(d, exist_ok=True)
    return d


def setup_env_and_logging(ddir: str):
    """Pfad der Konfiguration und Protokolldatei setzen. Muss vor dem Import von app.main laufen, das die
    Umgebung beim Laden liest."""
    os.makedirs(ddir, exist_ok=True)
    os.environ["COLLECTOR_DB"] = os.path.join(ddir, "collector.db")
    handlers = [logging.FileHandler(os.path.join(ddir, "datacollector.log"), encoding="utf-8")]
    if sys.stderr:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers, force=True)


def _t(text: str) -> str:
    """Meldungen und Menü in der Sprache von Windows (Übersetzungen aus static/lang)."""
    try:
        from app import i18n
        return i18n.tr(text, i18n.system_lang())
    except Exception:
        return text


def info_box(text: str, title: str = APP_NAME):
    """Hinweisfenster; ohne Windows-Oberfläche nur Text."""
    text = _t(text)
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x40)
    except Exception:
        print(text)


def port_free(port: int) -> bool:
    """Lauscht auf diesem Port noch niemand?"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def message_box(text: str, title: str = APP_NAME):
    """Fehlerfenster; ohne Windows-Oberfläche nur Text."""
    text = _t(text)
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)
    except Exception:
        print(text, file=sys.stderr)


# ---------- Autostart (HKCU\...\Run) ----------
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _exe_cmd():
    """Befehl für den Autostart, als EXE oder aus dem Quellcode."""
    return f'"{sys.executable}"' if getattr(sys, "frozen", False) else f'"{sys.executable}" -m app.win_main'


def autostart_enabled() -> bool:
    """Steht das Programm im Autostart des Benutzers?"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except Exception:
        return False


def set_autostart(on: bool):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, _exe_cmd() + " --minimized")
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except FileNotFoundError:
                pass


# ---------- Server ----------
def run_server(port: int, host: str):
    import uvicorn
    from app.main import app
    from app.run import KEEP_ALIVE_S
    config = uvicorn.Config(app, host=host, port=port, log_config=None, access_log=False, timeout_keep_alive=KEEP_ALIVE_S)
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, name="uvicorn", daemon=True)
    t.start()
    return server, t


def start_network_server(internal_port: int, internal_host: str = "127.0.0.1"):
    """Zusätzlicher Web-Zugang im Netzwerk (Einstellung „Web-Zugang“ im Reiter Benutzer).
    Gleiche App, eigener Port, ohne zweiten Start des Collectors (lifespan aus)."""
    try:
        import uvicorn
        from app import auth, store
        from app.main import app
        from app.run import KEEP_ALIVE_S
        cfg = store.get_setting("web_access", {}) or {}
        if not cfg.get("enabled"):
            return None
        port = int(cfg.get("port") or 8090)
        if not auth.auth_active():
            logging.warning("Web-Zugang im Netzwerk nicht gestartet: es ist noch kein Benutzer angelegt")
            return None
        if internal_host != "127.0.0.1" and port == internal_port:
            return None  # läuft schon im Netzwerk auf diesem Port
        if not port_free(port):
            logging.error("Web-Zugang: Port %s ist belegt", port)
            return None
        kw = {}
        if cfg.get("https", True):
            from app.run import self_signed
            d = os.path.join(os.path.dirname(os.path.abspath(os.environ["COLLECTOR_DB"])), "tls")
            cert, key = self_signed(os.path.join(d, "cert.pem"), os.path.join(d, "key.pem"))
            kw = {"ssl_certfile": cert, "ssl_keyfile": key}
        config = uvicorn.Config(app, host="0.0.0.0", port=port, log_config=None, access_log=False, lifespan="off",
                                timeout_keep_alive=KEEP_ALIVE_S, **kw)
        server = uvicorn.Server(config)
        threading.Thread(target=server.run, name="uvicorn-netz", daemon=True).start()
        logging.info("Web-Zugang im Netzwerk auf Port %s", port)
        return server
    except Exception:
        logging.exception("Web-Zugang im Netzwerk")
        return None


def wait_ready(url: str, timeout: float = 30) -> bool:
    """Warten, bis der Webserver antwortet, sonst zeigt das Fenster eine Fehlerseite."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url + "/health", timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


def make_icon():
    """Symbol für den Infobereich, gezeichnet statt als Datei mitgeliefert."""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 4, 60, 60), 12, fill=(11, 107, 203))
    for i, h in enumerate((18, 30, 42)):
        d.rectangle((14 + i * 14, 52 - h, 22 + i * 14, 52), fill="white")
    return img


def gui(url: str, server, ddir: str, minimized: bool):
    """server=None: Fenster verbindet sich nur mit dem laufenden Windows-Dienst."""
    import pystray
    import webview
    from app import win_service

    webview.settings["ALLOW_DOWNLOADS"] = True
    state = {"quit": False}
    title = APP_NAME + (" (Windows-Dienst)" if server is None else "")
    window = webview.create_window(title, url, width=1280, height=860, min_size=(900, 600),
                                   hidden=minimized, text_select=True)

    def show(icon=None, item=None):
        window.show()
        window.restore()

    def toggle_autostart(icon, item):
        try:
            set_autostart(not autostart_enabled())
        except Exception as e:
            message_box(f"Autostart konnte nicht geändert werden:\n{e}")

    def open_dir(icon, item):
        os.startfile(ddir)

    def quit_app(icon, item):
        """Wirklich beenden: Das Schließen des Fensters blendet es sonst nur aus."""
        state["quit"] = True
        icon.stop()
        if server is not None:
            server.should_exit = True
        window.destroy()

    def install_service(icon, item):
        """Auf Dienstbetrieb umstellen. Der eigene Server muss vorher weg, sonst schreiben zwei Collector
        gleichzeitig."""
        if not message_yesno("Den Collector als Windows-Dienst einrichten?\n\n"
                             "Er läuft dann ohne Anmeldung dauerhaft im Hintergrund und startet mit Windows. "
                             "Die bisherige Konfiguration wird übernommen. Dieses Fenster wird dafür beendet "
                             "und kann danach wieder geöffnet werden (Administratorrechte nötig)."):
            return
        if server is not None:
            server.should_exit = True
            time.sleep(2)
        if win_service.run_elevated(["--service-install", "--migrate-from", ddir]):
            quit_app(icon, item)
        else:
            message_box("Dienst-Installation abgebrochen.")

    def remove_service(icon, item):
        if message_yesno("Windows-Dienst entfernen? Der Collector läuft danach nur noch, solange das Programm geöffnet ist."):
            if win_service.run_elevated(["--service-remove"]):
                quit_app(icon, item)

    def on_closing():
        """Fenster nur ausblenden, damit weiter aufgezeichnet wird; beim ersten Mal mit Hinweis."""
        if state["quit"]:
            return True
        window.hide()  # weiter im Tray sammeln
        if not state.get("hinted"):
            state["hinted"] = True
            try:
                tray_icon.notify("Läuft im Infobereich weiter. Beenden über Rechtsklick auf das Symbol.", APP_NAME)
            except Exception:
                pass
        return False

    window.events.closing += on_closing
    if server is None:
        menu = pystray.Menu(
            pystray.MenuItem(_t("Öffnen"), show, default=True),
            pystray.MenuItem(_t("Datenordner öffnen"), open_dir),
            pystray.MenuItem(_t("Windows-Dienst entfernen …"), remove_service),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(_t("Fenster schließen (Dienst läuft weiter)"), quit_app),
        )
    else:
        menu = pystray.Menu(
            pystray.MenuItem(_t("Öffnen"), show, default=True),
            pystray.MenuItem(_t("Mit Windows starten"), toggle_autostart, checked=lambda item: autostart_enabled()),
            pystray.MenuItem(_t("Als Windows-Dienst einrichten …"), install_service),
            pystray.MenuItem(_t("Datenordner öffnen"), open_dir),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(_t("Beenden"), quit_app),
        )
    tray_icon = pystray.Icon(APP_NAME, make_icon(), title, menu)
    tray_icon.run_detached()
    webview.start(private_mode=False, storage_path=os.path.join(ddir, "webview"))
    # Fenster weg (Beenden) -> alles stoppen
    if server is not None:
        server.should_exit = True
    try:
        tray_icon.stop()
    except Exception:
        pass


def message_yesno(text: str) -> bool:
    """Ja/Nein-Frage, im Zweifel Nein."""
    text = _t(text)
    try:
        import ctypes
        return ctypes.windll.user32.MessageBoxW(0, text, APP_NAME, 0x24) == 6
    except Exception:
        return False


def _wait_for_pid(pid: int, timeout_s: int):
    """Auf das Ende eines Prozesses warten (Neustart nach einem Update)."""
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x00100000, False, int(pid))   # SYNCHRONIZE
        if h:
            k.WaitForSingleObject(h, timeout_s * 1000)
            k.CloseHandle(h)
    except Exception:
        time.sleep(3)


def already_running() -> bool:
    """Ein Programm pro Benutzer (benannter Mutex)."""
    try:
        import ctypes
        ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\DatencollectorSingleInstance")
        return ctypes.windll.kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return False


def main():
    """Kommandozeile auswerten: Fenster, Dienstverwaltung oder Selbsttest."""
    ap = argparse.ArgumentParser(prog=APP_NAME)
    ap.add_argument("--port", type=int, default=int(os.environ.get("DATACOLLECTOR_PORT", "8091")),
                    help="interner Port (nur 127.0.0.1)")
    ap.add_argument("--data", default=os.environ.get("DATACOLLECTOR_DATA") or data_dir())
    ap.add_argument("--minimized", action="store_true")
    ap.add_argument("--no-window", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--host", default="127.0.0.1", help="nur für --service-install: 0.0.0.0 = WebUI im Netzwerk")
    ap.add_argument("--service-run", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--service-install", action="store_true")
    ap.add_argument("--service-remove", action="store_true")
    ap.add_argument("--service-status", action="store_true")
    ap.add_argument("--migrate-from", help=argparse.SUPPRESS)
    ap.add_argument("--service-user", help="Dienstkonto, z. B. FIRMA\\svc-collector oder FIRMA\\gmsa-collector$ (Standard: LocalSystem)")
    ap.add_argument("--service-password", help="Passwort des Dienstkontos (bei gMSA weglassen)")
    ap.add_argument("--quiet", action="store_true", help="keine Meldungsfenster (für Skripte)")
    ap.add_argument("--set-password", nargs=2, metavar=("BENUTZER", "PASSWORT"),
                    help="Notfall: lokalen Admin anlegen bzw. Passwort zurücksetzen")
    ap.add_argument("--wait-pid", type=int, help=argparse.SUPPRESS)  # nach Update: auf Ende der alten Version warten
    args = ap.parse_args()
    if args.wait_pid:
        _wait_for_pid(args.wait_pid, 30)

    if args.set_password:
        from app import win_service as _ws
        ddir = _ws.service_data_dir() if _ws.status() else args.data
        setup_env_and_logging(ddir)
        import contextlib, io
        from app import auth
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = auth._cli(["set-password", *args.set_password, "admin"])
        (print if args.quiet else info_box)(buf.getvalue().strip() + f"\nDaten: {ddir}")
        return code

    from app import win_service
    if args.service_run:
        win_service.run_as_service()
        return 0
    if args.service_install or args.service_remove or args.service_status:
        say = (lambda t: print(t)) if args.quiet else info_box
        if args.service_status:
            st = win_service.status()
            print(st or "nicht installiert")
            return 0 if st == "running" else 1
        if not win_service.is_admin():
            message_box("Dafür sind Administratorrechte nötig (Rechtsklick → Als Administrator ausführen).")
            return 1
        try:
            if args.service_install:
                target = win_service.prepare_data_dir()
                src = os.path.join(args.migrate_from or data_dir(), "collector.db")
                dst = os.path.join(target, "collector.db")
                if os.path.exists(src) and not os.path.exists(dst):
                    import shutil
                    shutil.copy2(src, dst)
                    if os.path.exists(src + "-wal"):   # WAL-Modus: noch nicht übernommene Änderungen mitnehmen
                        shutil.copy2(src + "-wal", dst + "-wal")
                    for sub in ("opcua",):
                        if os.path.isdir(os.path.join(os.path.dirname(src), sub)):
                            shutil.copytree(os.path.join(os.path.dirname(src), sub), os.path.join(target, sub),
                                            dirs_exist_ok=True)
                port = args.port if "--port" in sys.argv else win_service.DEFAULT_PORT
                pw = args.service_password
                if args.service_user and not args.service_user.endswith("$") and not pw and not args.quiet:
                    import getpass
                    try:
                        pw = getpass.getpass(f"Passwort für {args.service_user}: ")
                    except Exception:
                        pw = None
                msg = win_service.install(port, args.host, args.service_user, pw)
                say(msg + f"\n\nDaten: {target}\nZur Bedienung einfach Datencollector.exe öffnen"
                    + (f" oder im Browser http://<server>:{port}" if args.host != "127.0.0.1" else "") + ".")
            else:
                say(win_service.remove())
            return 0
        except Exception as e:
            message_box(f"Fehler: {e}")
            return 1

    # Läuft der Dienst? Dann nur das Fenster zur Bedienung öffnen
    if not args.selftest and not args.no_window and win_service.status() == "running":
        # Port und Adresse des Dienstes, nicht die Vorgabe: Dort könnte ein fremdes Programm lauschen
        sport, shost = win_service.installed_port()
        url = f"http://{'127.0.0.1' if shost in ('0.0.0.0', '::', '') else shost}:{sport}"
        if wait_ready(url, 10):
            if already_running():
                message_box("Das Fenster ist bereits geöffnet (Symbol im Infobereich).")
                return 0
            gui(url, None, win_service.service_data_dir(), args.minimized)
            return 0
        message_box("Der Windows-Dienst läuft, antwortet aber nicht. Log: "
                    + os.path.join(win_service.service_data_dir(), "datacollector.log"))
        return 1

    setup_env_and_logging(args.data)

    if not args.selftest and already_running():
        message_box("Der Datencollector läuft bereits. Öffnen über das Symbol im Infobereich (rechts unten).")
        return 0
    if not port_free(args.port):
        message_box(f"Interner Port {args.port} ist belegt. Programm mit --port <andere Nummer> starten.")
        return 1

    # Schlüssel, mit dem sich das eigene Fenster ohne Passwort anmeldet (nur diesem Prozess bekannt)
    import secrets
    local_token = secrets.token_urlsafe(32)
    os.environ["DATACOLLECTOR_LOCAL_TOKEN"] = local_token
    server, thread = run_server(args.port, "127.0.0.1")
    url = f"http://127.0.0.1:{args.port}"
    # started: Antwortet auf dem Port ein anderes Programm, darf es den Schlüssel nicht bekommen
    if not wait_ready(url) or not server.started or not thread.is_alive():
        message_box("Der Collector ist nicht gestartet. Details im Log:\n" + os.path.join(args.data, "datacollector.log"))
        return 1
    net_server = None if args.selftest else start_network_server(args.port)

    if args.selftest:
        import json
        def get(path):
            req = urllib.request.Request(url + path, headers={"Cookie": f"dc_local={local_token}"})
            return urllib.request.urlopen(req, timeout=5)
        with get("/api/plugins") as r:
            plugins = sorted(p["type_id"] for p in json.load(r))
        with get("/api/target-types") as r:
            ttypes = sorted(t["type_id"] for t in json.load(r))
        with get("/") as r:
            ok_ui = b"Datencollector" in r.read()
        with urllib.request.urlopen(url + "/api/i18n", timeout=5) as r:
            langs = json.load(r).get("languages", {})
        print("Sprachen:", sorted(langs))
        ok_ui = ok_ui and len(langs) >= 8
        # ohne Anmeldung muss die API gesperrt sein
        try:
            urllib.request.urlopen(url + "/api/connections", timeout=5)
            ok_auth = False
        except urllib.error.HTTPError as e:
            ok_auth = e.code == 401
        print("Zugriffsschutz:", ok_auth)
        try:
            import webview, pystray  # noqa: F401  (prüfen, dass GUI-Teile im Paket sind)
            ok_gui = True
        except Exception as e:
            print("GUI-Import fehlgeschlagen:", e)
            ok_gui = False
        drivers = {}
        for mod in ("pymssql", "pymysql", "psycopg", "s7commplus", "s7", "pymodbus", "paho.mqtt.client", "influxdb_client", "asyncua.sync",
                    "win32serviceutil", "servicemanager", "apprise", "requests", "requests.auth", "pysnmp.hlapi.v3arch.asyncio", "serial", "serial.urlhandler.protocol_socket", "ldap3", "xknx", "xknx.io", "xknx.dpt", "pyzipper", "defusedxml.ElementTree", "smbclient", "spnego", "minio", "bacpypes3.app", "pycomm3"):
            try:
                __import__(mod)
                drivers[mod] = "ok"
            except Exception as e:
                drivers[mod] = f"FEHLER {e}"
        try:
            import psycopg
            drivers["psycopg-impl"] = psycopg.pq.__impl__
        except Exception as e:
            drivers["psycopg-impl"] = f"FEHLER {e}"
        try:
            from app import report
            drivers["report-pdf"] = "ok" if report.selftest() > 1000 else "FEHLER leeres PDF"
        except Exception as e:   # z. B. Schrift nicht im Paket
            drivers["report-pdf"] = f"FEHLER {e}"
        try:   # Lizenztexte im Paket, auch die nur für Windows
            with get("/api/licenses") as r:
                lic = r.read().decode("utf-8")
            fehlt = [t for t in ("pymssql", "pywebview", "pystray", "WebView2", "Python 3") if t not in lic]
            drivers["lizenzen"] = f"FEHLER ohne {', '.join(fehlt)}" if fehlt else "ok"
        except Exception as e:
            drivers["lizenzen"] = f"FEHLER {e}"
        try:   # MCP-Server: SDK im Paket und /mcp antwortet (tools/list über das eigene Fenster-Cookie)
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}).encode()
            req = urllib.request.Request(url + "/mcp", data=body, method="POST", headers={
                "Cookie": f"dc_local={local_token}", "X-DC": "1", "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream"})
            with urllib.request.urlopen(req, timeout=10) as r:
                n = len(json.load(r)["result"]["tools"])
            drivers["mcp"] = "ok" if n >= 10 else f"FEHLER nur {n} Werkzeuge"
        except Exception as e:
            drivers["mcp"] = f"FEHLER {e}"
        print("Treiber:", drivers)
        logging.getLogger("selftest").info("Treiber: %s", drivers)
        ok_drivers = all(v == "ok" for k, v in drivers.items() if k != "psycopg-impl") and drivers["psycopg-impl"] == "binary"
        print("Plugins:", plugins)
        print("Ziele:", ttypes)
        print("Oberflaeche:", ok_ui, "GUI-Module:", ok_gui)
        server.should_exit = True
        thread.join(10)
        need_db = {"sqlite", "influxdb", "influxdb3", "mssql", "mariadb", "postgres", "timescaledb"}
        if need_db - set(ttypes):
            logging.getLogger("selftest").error("Datenbanktypen fehlen: %s", sorted(need_db - set(ttypes)))
        need = {"s7plus", "s7putget", "modbus_tcp", "mqtt", "opcua", "simulator", "mssql", "mariadb", "postgres",
                "http_json", "shelly", "tasmota", "homeassistant", "ipsymcon",
                "modbus_rtu", "snmp", "sml_d0", "tasmota_meter", "aiontheedge", "fronius_api", "evcc", "keba", "goe", "knx", "formula", "bacnet", "enip", "creality"}
        return 0 if need <= set(plugins) and need_db <= set(ttypes) and ok_ui and ok_gui and ok_drivers and ok_auth else 2

    if args.no_window:
        try:
            while thread.is_alive():
                thread.join(1)
        except KeyboardInterrupt:
            server.should_exit = True
    else:
        gui(url + "/local-login?t=" + local_token, server, args.data, args.minimized)
    if net_server is not None:
        net_server.should_exit = True
    thread.join(10)
    return 0


if __name__ == "__main__":
    sys.exit(main())
