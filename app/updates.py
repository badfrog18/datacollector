"""Update-Suche und (nur Windows) Update mit einem Klick.

* Alle Versionen: alle 12 h die neueste Version auf GitHub abfragen (nur ein GET an api.github.com, keine
  Daten über die Installation). Abschaltbar in der Oberfläche oder mit UPDATE_CHECK=0.
* Docker/Unraid und Linux-Dienst: nur Hinweis mit Anleitung (Update läuft über Unraid bzw. install.sh,
  weil der Collector dort absichtlich keine Rechte hat, sich selbst auszutauschen).
* Windows (EXE bzw. Dienst): Download der neuen EXE aus dem GitHub-Release, Prüfung gegen SHA256SUMS.txt
  desselben Releases, Austausch der EXE und Neustart.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import subprocess
import sys
import threading
import time

from . import store

log = logging.getLogger(__name__)

REPO = "badfrog18/datacollector"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DL_PREFIX = f"https://github.com/{REPO}/releases/download/"
EXE_NAME = "Datencollector.exe"
SUMS_NAME = "SHA256SUMS.txt"
INTERVAL_S = 12 * 3600
MAX_EXE = 400 * 1024 * 1024
_VER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")

_lock = threading.Lock()
_state: dict = {"status": "idle"}      # idle | installing | restarting | error
_thread: threading.Thread | None = None
_version = "0"


def vtuple(v: str):
    """„v1.2.3“ als (1, 2, 3) zum Vergleichen, None bei anderen Schreibweisen."""
    m = _VER.match((v or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def env_disabled() -> bool:
    """Update-Suche per UPDATE_CHECK=0 abgeschaltet? Geht vor der Einstellung in der Oberfläche."""
    return os.environ.get("UPDATE_CHECK", "1").strip().lower() in ("0", "false", "nein", "aus", "no")


def enabled() -> bool:
    return not env_disabled() and bool((store.get_setting("update_cfg", {}) or {}).get("enabled", True))


def set_enabled(on: bool):
    store.set_setting("update_cfg", {"enabled": bool(on)})


def kind() -> str:
    """Art der Installation, davon hängt die Anleitung zum Aktualisieren ab."""
    rt = os.environ.get("DC_RUNTIME", "")
    if rt:
        return rt                                   # docker | linux-service | windows-service
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        return "windows"
    if os.path.exists("/.dockerenv"):
        return "docker"
    return "python"


def can_install() -> bool:
    """Update mit einem Klick gibt es nur für die fertige Windows-EXE."""
    return kind() in ("windows", "windows-service") and getattr(sys, "frozen", False)


HOWTO = {
    "docker": "Unraid: Reiter Docker → „Nach Updates suchen“ → beim Datencollector „Update anwenden“. "
              "Sonst: docker pull ghcr.io/badfrog18/datacollector:latest und Container neu erstellen.",
    "linux-service": "Auf dem Raspberry Pi bzw. Linux-Rechner ausführen: curl -fsSL "
                     "https://raw.githubusercontent.com/badfrog18/datacollector/main/linux/install.sh | sudo bash "
                     "(Daten und Einstellungen bleiben erhalten).",
    "python": "Neue Version von GitHub holen (git pull) und neu starten.",
    "windows": "Mit „Jetzt installieren“ wird die neue Version geladen, geprüft und das Programm neu gestartet.",
    "windows-service": "Mit „Jetzt installieren“ wird die neue Version geladen, geprüft und der Dienst neu gestartet.",
}


def state() -> dict:
    """Ergebnis der letzten Suche und Stand einer laufenden Installation."""
    last = store.get_setting("update_last", {}) or {}
    latest = last.get("latest")
    newer = bool(latest and vtuple(latest) and vtuple(_version) and vtuple(latest) > vtuple(_version))
    with _lock:
        st = dict(_state)
    return {"current": _version, "enabled": enabled(), "env_disabled": env_disabled(), "kind": kind(),
            "can_install": can_install() and newer, "howto": HOWTO.get(kind(), ""), "newer": newer, **last, **st}


CHANGELOG_URL = f"https://github.com/{REPO}/blob/main/CHANGELOG.md"
RELEASES_URL = f"https://github.com/{REPO}/releases"
_changelog: dict | None = None


def _changelog_path() -> str:
    """CHANGELOG.md liegt neben dem Ordner app (Docker, Linux, Python) bzw. im EXE-Paket."""
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "CHANGELOG.md")


def changelog() -> dict:
    """Änderungen der laufenden Version aus dem mitgelieferten CHANGELOG.md (offline, einmal gelesen)."""
    global _changelog
    if _changelog is None:
        notes = ""
        try:
            with open(_changelog_path(), encoding="utf-8") as f:
                m = re.search(rf"^## \[{re.escape(_version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", f.read(), re.S | re.M)
            notes = m.group(1).strip()[:50000] if m else ""
        except OSError as e:
            log.info("CHANGELOG.md nicht lesbar: %s", e)
        _changelog = {"version": _version, "notes": notes, "url": CHANGELOG_URL, "releases": RELEASES_URL}
    return _changelog


def _session():
    """HTTP-Sitzung für GitHub."""
    import requests
    s = requests.Session()
    s.headers.update({"User-Agent": f"datacollector/{_version}", "Accept": "application/vnd.github+json"})
    return s


def check() -> dict:
    """Neueste Version abfragen und merken."""
    try:
        r = _session().get(API, timeout=15)
        r.raise_for_status()
        d = r.json()
        tag = str(d.get("tag_name") or "")
        if not vtuple(tag):
            raise ValueError(f"Unerwartete Versionsangabe {tag[:30]!r}")
        assets = {a.get("name"): a.get("browser_download_url") for a in d.get("assets") or []}
        last = {"latest": tag.lstrip("v"), "url": str(d.get("html_url") or "")[:300],
                "notes": str(d.get("body") or "")[:4000], "published": str(d.get("published_at") or "")[:40],
                "has_exe": EXE_NAME in assets, "has_sums": SUMS_NAME in assets,
                "checked_at": int(time.time()), "error": None}
    except Exception as e:
        last = {**(store.get_setting("update_last", {}) or {}), "checked_at": int(time.time()),
                "error": f"{type(e).__name__}: {str(e)[:200]}"}
        log.info("Update-Suche fehlgeschlagen: %s", last["error"])
    store.set_setting("update_last", last)
    return state()


def _maybe_notify(st: dict):
    """Auf eine neue Version einmal hinweisen, nicht bei jeder Suche."""
    if not st.get("newer"):
        return
    if store.get_setting("update_notified") == st["latest"]:
        return
    store.set_setting("update_notified", st["latest"])
    try:
        from . import notify
        cfg = notify.get_cfg()
        if cfg.get("enabled") and cfg.get("channels"):
            notify.send(cfg["channels"], f"Datencollector {st['latest']} verfügbar",
                        f"Installiert: {st['current']}. {st.get('howto', '')}\n{st.get('url', '')}")
    except Exception as e:
        log.info("Update-Hinweis nicht gesendet: %s", e)


def _loop():
    """Regelmäßig suchen, das erste Mal eine Minute nach dem Start."""
    time.sleep(60)
    while True:
        if enabled():
            st = check()
            if st.get("newer"):
                log.warning("Neue Version %s verfügbar (installiert: %s)", st["latest"], st["current"])
                _maybe_notify(st)
        time.sleep(INTERVAL_S)


def start(version: str):
    global _thread, _version
    _version = version
    _cleanup_old()
    if _thread is None:
        _thread = threading.Thread(target=_loop, name="update-check", daemon=True)
        _thread.start()


# ------------------------------------------------------------------ Windows
def _cleanup_old():
    if getattr(sys, "frozen", False):
        old = sys.executable + ".old"
        try:
            if os.path.exists(old):
                os.remove(old)
        except OSError:
            pass


def _download(sess, url: str, dest: str, limit: int) -> str:
    """Datei laden (nur aus den Releases dieses Projekts), SHA-256 zurückgeben."""
    if not url.startswith(DL_PREFIX):
        raise ValueError("Download-Adresse gehört nicht zu diesem Projekt")
    h, n = hashlib.sha256(), 0
    with sess.get(url, timeout=60, stream=True) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                n += len(chunk)
                if n > limit:
                    raise ValueError("Datei zu groß")
                h.update(chunk)
                f.write(chunk)
    return h.hexdigest()


def _set(**kw):
    """Stand der Installation für die Oberfläche setzen."""
    with _lock:
        _state.update(kw)


def install(data_dir: str):
    """Im Hintergrund: laden, prüfen, austauschen, neu starten."""
    if not can_install():
        raise RuntimeError("Update mit einem Klick gibt es nur für das Windows-Programm")
    with _lock:
        if _state.get("status") in ("installing", "restarting"):
            raise RuntimeError("Update läuft bereits")
        _state.update(status="installing", message="Neue Version wird geladen …", error=None)
    threading.Thread(target=_install, args=(data_dir,), name="update-install", daemon=True).start()


def _install(data_dir: str):
    """Neue EXE laden, Prüfsumme vergleichen, austauschen und neu starten. Ohne passende Prüfsumme passiert
    nichts."""
    try:
        sess = _session()
        r = sess.get(API, timeout=15)
        r.raise_for_status()
        d = r.json()
        tag = str(d.get("tag_name") or "").lstrip("v")
        if not (vtuple(tag) and vtuple(tag) > vtuple(_version)):
            raise RuntimeError("Keine neuere Version gefunden")
        assets = {a.get("name"): a.get("browser_download_url") or "" for a in d.get("assets") or []}
        if EXE_NAME not in assets or SUMS_NAME not in assets:
            raise RuntimeError("Release enthält keine EXE mit Prüfsumme – bitte manuell von GitHub laden")
        upd = os.path.join(data_dir, "update")
        os.makedirs(upd, exist_ok=True)
        sums_file = os.path.join(upd, SUMS_NAME)
        _download(sess, assets[SUMS_NAME], sums_file, 64 * 1024)
        expected = None
        with open(sums_file, encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) == 2 and parts[1].lstrip("*") == EXE_NAME and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
                    expected = parts[0].lower()
        if not expected:
            raise RuntimeError("Prüfsumme für die EXE fehlt im Release")
        new = os.path.join(upd, f"Datencollector-{tag}.exe")
        got = _download(sess, assets[EXE_NAME], new + ".part", MAX_EXE)
        if got != expected:
            os.remove(new + ".part")
            raise RuntimeError("Prüfsumme stimmt nicht – Download verworfen")
        os.replace(new + ".part", new)
        _set(message="Prüfsumme OK, Programm wird ausgetauscht …")
        _swap_and_restart(new, tag)
    except Exception as e:
        log.error("Update fehlgeschlagen: %s", e)
        _set(status="error", message=None, error=str(e)[:300])


def _swap_and_restart(new: str, tag: str):
    """EXE austauschen: laufende umbenennen, neue an ihren Platz kopieren. Schlägt das Kopieren fehl, kommt
    die alte zurück."""
    import shutil
    target = sys.executable
    old = target + ".old"
    try:
        if os.path.exists(old):
            os.remove(old)
        os.rename(target, old)              # laufende EXE darf umbenannt werden
    except OSError as e:
        raise RuntimeError(f"Keine Schreibrechte auf {os.path.dirname(target)} ({e.strerror}). "
                           "Bitte die neue Version als Administrator starten.") from e
    try:
        shutil.copy2(new, target)
    except OSError as e:
        os.rename(old, target)
        raise RuntimeError(f"EXE konnte nicht ersetzt werden: {e.strerror}") from e
    try:
        os.remove(new)
    except OSError:
        pass
    log.warning("Update auf %s installiert, Neustart", tag)
    _set(status="restarting", message=f"Version {tag} installiert, Neustart …")
    if kind() == "windows-service":
        # Dienst endet ohne Stopp-Meldung -> Windows startet ihn laut Wiederherstellungsoptionen nach 5 s neu
        threading.Timer(2, lambda: os._exit(3)).start()
    else:
        args, skip = [], False
        for a in sys.argv[1:]:
            if skip:
                skip = False
            elif a == "--wait-pid":
                skip = True
            elif a != "--minimized":
                args.append(a)
        flags = 0x00000008 | 0x00000200     # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        subprocess.Popen([target, *args, "--wait-pid", str(os.getpid())], creationflags=flags, close_fds=True)
        threading.Timer(2, lambda: os._exit(0)).start()
