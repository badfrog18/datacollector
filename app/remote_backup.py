"""Zusätzliches Sicherungsziel: Kopie der Konfig-Sicherungen auf eine SMB-Freigabe, einen S3-kompatiblen
Speicher (AWS, MinIO, Backblaze B2, Wasabi …) oder WebDAV (Nextcloud, ownCloud, viele NAS).

* Nach jeder Sicherung (automatisch, manuell, vor einer Wiederherstellung) und einmal nach dem Start wird
  abgeglichen: Was lokal liegt und am Ziel fehlt, wird hochgeladen. Hochgeladene Sicherungen werden nicht
  übertragen. Am Ziel bleiben die letzten N automatischen Sicherungen, die übrigen bleiben, bis man sie löscht.
* Optional verschlüsselt (AES-256-Zip, mit 7-Zip zu öffnen). Die Sicherung enthält Passwörter, deshalb ist das
  für fremde Speicher dringend empfohlen. Die Passphrase kommt aus der Konfiguration oder der Umgebungsvariable
  BACKUP_PASSPHRASE (hat Vorrang) und wird nie protokolliert oder an die Oberfläche gegeben.
* Fehler: Zeitüberschreitung je Anfrage, Wiederholung nach 1, 5, 15 min, dann stündlich. Der Fehler steht in der
  Überwachung, die über die Benachrichtigungskanäle meldet.
"""
from __future__ import annotations

import io
import logging
import os
import re
import threading
import time
from urllib.parse import quote, unquote, urlparse

from . import backup, store
from .plugins.base import Field
from .secretutil import ADDRESS_KEYS, SECRET, SecretReuseError, merge

log = logging.getLogger(__name__)

TIMEOUT = 30                     # Sekunden je Anfrage
CONNECT_TIMEOUT = 10
RETRY_S = (60, 300, 900)         # danach stündlich
MIN_PASS = 12
ENV_PASS = "BACKUP_PASSPHRASE"
UPLOAD_KINDS = ("auto", "manuell", "vor-wiederherstellung")
REMOTE_RX = re.compile(r"^(auto|manuell|vor-wiederherstellung)-(\d{8}-\d{6})(-\d+)?\.db(\.zip)?$")
TEST_NAME = ".datacollector-test"
DEFAULTS = {"enabled": False, "type": "smb", "params": {}, "keep": 30, "encrypt": True, "passphrase": ""}

TYPES = {
    "smb": {
        "label": "SMB-Freigabe (Windows, NAS)",
        "fields": [
            Field("server", "Server", required=True, help="Name oder IP-Adresse, z. B. 192.168.178.10"),
            Field("share", "Freigabe", required=True, help="Name der Freigabe, z. B. backup"),
            Field("path", "Unterordner", help="z. B. datacollector – wird angelegt, falls er fehlt"),
            Field("user", "Benutzer", help="Domänenkonto als DOMÄNE\\benutzer"),
            Field("password", "Passwort", "password"),
            Field("port", "Port", "number", 445),
            Field("encrypt_transport", "SMB-Verschlüsselung erzwingen (SMB 3)", "bool", False),
        ],
    },
    "s3": {
        "label": "S3-kompatibel (AWS, MinIO, Backblaze B2, Wasabi …)",
        "fields": [
            Field("endpoint", "Endpunkt-URL", required=True,
                  help="z. B. https://s3.eu-central-1.amazonaws.com, https://s3.eu-central-003.backblazeb2.com, http://192.168.178.60:9000"),
            Field("region", "Region", help="z. B. eu-central-1; leer = automatisch"),
            Field("bucket", "Bucket", required=True, help="muss bereits existieren"),
            Field("prefix", "Ordner im Bucket", help="z. B. datacollector"),
            Field("access_key", "Access Key", required=True),
            Field("secret_key", "Secret Key", "password", required=True),
            Field("verify_tls", "Zertifikat prüfen", "bool", True),
        ],
    },
    "webdav": {
        "label": "WebDAV (Nextcloud, ownCloud, NAS)",
        "fields": [
            Field("url", "Ordner-URL", required=True,
                  help="Nextcloud: https://cloud.example.com/remote.php/dav/files/BENUTZER/Backups – Ordner wird angelegt, falls er fehlt"),
            Field("user", "Benutzer"),
            Field("password", "Passwort", "password", help="Bei Nextcloud ein App-Passwort verwenden"),
            Field("verify_tls", "Zertifikat prüfen", "bool", True),
        ],
    },
}
_ADDRESS = ADDRESS_KEYS | {"share", "path", "bucket", "prefix", "region", "encrypt_transport"}

_lock = threading.Lock()          # nur ein Abgleich gleichzeitig
_kick = threading.Event()
_stop = threading.Event()
_thread: threading.Thread | None = None
_state = {"last_ok": None, "last_error": "", "sent": 0, "deleted": 0, "remote_count": None, "fails": 0}


class RemoteError(ValueError):
    """Problem mit dem zusätzlichen Sicherungsziel; der Text wird angezeigt."""

    pass


# ---------- Einstellungen ----------
def _pw_fields(typ):
    return {f.key for f in TYPES.get(typ, {}).get("fields", []) if f.type == "password"}


def cfg() -> dict:
    """Einstellungen mit Vorgaben ergänzt, Zugangsdaten im Klartext. Für die Oberfläche masked_cfg() nehmen."""
    c = {**DEFAULTS, **(store.get_setting("backup_remote", {}) or {})}
    c["params"] = dict(c.get("params") or {})
    return c


def passphrase(c: dict | None = None) -> str:
    """Passwort der Verschlüsselung; die Umgebungsvariable hat Vorrang vor der Einstellung."""
    return os.environ.get(ENV_PASS) or (c or cfg()).get("passphrase") or ""


def masked_cfg() -> dict:
    """Einstellungen für die Oberfläche, Zugangsdaten durch Sternchen ersetzt."""
    c = cfg()
    pw = _pw_fields(c["type"])
    c["params"] = {k: (SECRET if k in pw and v else v) for k, v in c["params"].items()}
    c["passphrase"] = SECRET if c.get("passphrase") else ""
    c["passphrase_env"] = bool(os.environ.get(ENV_PASS))
    return c


def _clean(new: dict) -> dict:
    """Eingaben prüfen und auf die Felder des gewählten Ziels reduzieren."""
    typ = new.get("type")
    if typ not in TYPES:
        raise RemoteError("Unbekannte Art des Sicherungsziels")
    params = {}
    for f in TYPES[typ]["fields"]:
        v = (new.get("params") or {}).get(f.key, f.default)
        if f.type == "bool":
            v = bool(v)
        elif f.type == "number":
            try:
                v = int(v if v not in (None, "") else f.default)
            except (TypeError, ValueError):
                raise RemoteError(f"{f.label}: keine Zahl")
            if not 1 <= v <= 65535:
                raise RemoteError(f"{f.label}: ungültig")
        else:
            v = "" if v is None else str(v)
            if f.type != "password":
                v = v.strip()
            if len(v) > 500 or any(ord(ch) < 32 for ch in v):
                raise RemoteError(f"{f.label}: ungültig")
        if f.required and v in ("", None):
            raise RemoteError(f"{f.label}: Pflichtfeld")
        params[f.key] = v
    for k in ("path", "prefix"):
        if k in params:
            parts = [p for p in re.split(r"[\\/]+", params[k]) if p]
            if any(p in (".", "..") for p in parts):
                raise RemoteError("Ordner darf kein . oder .. enthalten")
            params[k] = "/".join(parts)
    if typ == "smb" and re.search(r"[\\/]", params["share"]):
        raise RemoteError("Freigabe: nur der Name, ohne \\ oder /")
    for k in ("endpoint", "url"):
        if k in params:
            u = urlparse(params[k])
            if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.query:
                raise RemoteError(f"{k}: bitte eine http(s)-Adresse ohne Zugangsdaten angeben")
            if k == "endpoint" and u.path not in ("", "/"):
                raise RemoteError("Endpunkt-URL ohne Pfad angeben, den Bucket im eigenen Feld")
    keep = int(new.get("keep") or DEFAULTS["keep"])
    if not 1 <= keep <= 365:
        raise RemoteError("Aufbewahrung: 1 bis 365")
    return {"enabled": bool(new.get("enabled")), "type": typ, "params": params, "keep": keep,
            "encrypt": bool(new.get("encrypt")), "passphrase": new.get("passphrase") or ""}


def merged(new: dict) -> dict:
    """Formularwerte prüfen und maskierte Geheimnisse ("********") durch die gespeicherten ersetzen."""
    old = cfg()
    c = _clean(new)
    same_type = old.get("type") == c["type"]
    if not same_type and SECRET in c["params"].values():
        raise SecretReuseError("Art des Ziels geändert – bitte Passwort/Schlüssel neu eingeben")
    c["params"] = merge(c["params"], old["params"] if same_type else {}, _ADDRESS)
    if c["passphrase"] == SECRET:
        c["passphrase"] = old.get("passphrase") or ""
    if c["encrypt"]:
        if len(passphrase(c)) < MIN_PASS:
            raise RemoteError(f"Passphrase für die Verschlüsselung: mindestens {MIN_PASS} Zeichen")
    return c


def save(new: dict) -> dict:
    """Einstellungen speichern und gleich einen Abgleich anstoßen."""
    c = merged(new)
    store.set_setting("backup_remote", c)
    _state.update(last_error="", fails=0)
    if c["enabled"]:
        _kick.set()
    return masked_cfg()


# ---------- Verschlüsselung (AES-256-Zip, mit 7-Zip lesbar) ----------
def encrypt(name: str, data: bytes, pw: str) -> bytes:
    import pyzipper
    buf = io.BytesIO()
    with pyzipper.AESZipFile(buf, "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as z:
        z.setpassword(pw.encode("utf-8"))
        z.setencryption(pyzipper.WZ_AES, nbits=256)
        z.writestr(name, data)
    return buf.getvalue()


def decrypt(data: bytes, pw: str, max_size: int) -> bytes:
    """Verschlüsselte Sicherung (.db.zip) entpacken. Genau eine .db-Datei, Größe begrenzt."""
    import pyzipper
    try:
        with pyzipper.AESZipFile(io.BytesIO(data)) as z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            if len(infos) != 1 or not infos[0].filename.endswith(".db"):
                raise RemoteError("Zip enthält nicht genau eine Sicherungsdatei (.db)")
            if infos[0].file_size > max_size:
                raise RemoteError("Datei zu groß")
            if not pw:
                raise RemoteError("Verschlüsselte Sicherung: bitte Passphrase angeben")
            z.setpassword(pw.encode("utf-8"))
            try:
                # Nur max_size + 1 Bytes lesen, nicht der Größenangabe im Zip-Kopf vertrauen
                with z.open(infos[0]) as f:
                    out = f.read(max_size + 1)
            except RuntimeError:
                raise RemoteError("Falsche Passphrase")
            if len(out) > max_size:
                raise RemoteError("Datei zu groß")
            return out
    except (pyzipper.BadZipFile, EOFError):
        raise RemoteError("Keine gültige Zip-Datei")


# ---------- Ziele ----------
class _Target:
    def __init__(self, p: dict):
        self.p = p

    def open(self): ...
    def close(self): ...
    def ensure_dir(self): ...
    def list(self) -> list[str]: raise NotImplementedError
    def put(self, name: str, data: bytes): raise NotImplementedError
    def delete(self, name: str): raise NotImplementedError

    def where(self) -> str:
        return ""


class _SMB(_Target):
    """Windows-Freigabe über smbprotocol, ohne sie im System einzubinden."""

    def open(self):
        import smbclient
        self.cache = {}
        p = self.p
        smbclient.register_session(p["server"], username=p.get("user") or None, password=p.get("password") or None,
                                   port=int(p.get("port") or 445), encrypt=bool(p.get("encrypt_transport")) or None,
                                   connection_timeout=CONNECT_TIMEOUT, connection_cache=self.cache)

    def close(self):
        import smbclient
        try:
            smbclient.reset_connection_cache(fail_on_error=False, connection_cache=self.cache)
        except Exception:
            pass

    def _dir(self):
        """UNC-Pfad des Zielordners."""
        d = rf"\\{self.p['server']}\{self.p['share']}"
        return d + ("\\" + self.p["path"].replace("/", "\\") if self.p.get("path") else "")

    def _kw(self):
        """Parameter für jeden Aufruf: eigener Verbindungsspeicher, damit sich zwei Ziele nicht in die Quere
        kommen."""
        return {"connection_cache": self.cache, "port": int(self.p.get("port") or 445)}

    def ensure_dir(self):
        import smbclient
        smbclient.makedirs(self._dir(), exist_ok=True, **self._kw())

    def list(self):
        import smbclient
        return smbclient.listdir(self._dir(), **self._kw())

    def put(self, name, data):
        """Erst unter .tmp schreiben, dann umbenennen, damit keine halbe Datei liegen bleibt."""
        import smbclient
        tmp = f"{self._dir()}\\{name}.tmp"
        with smbclient.open_file(tmp, mode="wb", **self._kw()) as f:
            f.write(data)
        smbclient.replace(tmp, f"{self._dir()}\\{name}", **self._kw())

    def delete(self, name):
        import smbclient
        smbclient.remove(f"{self._dir()}\\{name}", **self._kw())

    def where(self):
        return self._dir()


class _S3(_Target):
    """S3-kompatibler Speicher über die MinIO-Bibliothek."""

    def open(self):
        import certifi
        import urllib3
        from minio import Minio
        p = self.p
        u = urlparse(p["endpoint"])
        verify = p.get("verify_tls", True)
        http = urllib3.PoolManager(
            timeout=urllib3.Timeout(connect=CONNECT_TIMEOUT, read=TIMEOUT),
            retries=urllib3.Retry(total=2, backoff_factor=1, status_forcelist=[500, 502, 503, 504]),
            cert_reqs="CERT_REQUIRED" if verify else "CERT_NONE", ca_certs=certifi.where() if verify else None)
        self.http = http
        self.c = Minio(u.netloc, access_key=p["access_key"], secret_key=p["secret_key"], secure=u.scheme == "https",
                       region=p.get("region") or None, http_client=http)
        self.prefix = (p.get("prefix") + "/") if p.get("prefix") else ""

    def close(self):
        try:
            self.http.clear()
        except Exception:
            pass

    def ensure_dir(self):
        """Buckets legt der Collector nicht selbst an, er prüft nur."""
        if not self.c.bucket_exists(self.p["bucket"]):
            raise RemoteError(f"Bucket „{self.p['bucket']}“ nicht gefunden")

    def list(self):
        return [o.object_name[len(self.prefix):] for o in self.c.list_objects(self.p["bucket"], prefix=self.prefix)
                if not o.is_dir]

    def put(self, name, data):
        self.c.put_object(self.p["bucket"], self.prefix + name, io.BytesIO(data), len(data))

    def delete(self, name):
        self.c.remove_object(self.p["bucket"], self.prefix + name)

    def where(self):
        return f"{self.p['endpoint'].rstrip('/')}/{self.p['bucket']}/{self.prefix}"


WEBDAV_ANSWER_MAX = 10 * 1024 * 1024   # die Dateiliste ist die größte Antwort


class _WebDAV(_Target):
    """WebDAV, z. B. Nextcloud. Kommt mit wenigen HTTP-Methoden aus, daher ohne eigene Bibliothek."""

    def open(self):
        import requests
        self.s = requests.Session()
        if self.p.get("user"):
            self.s.auth = (self.p["user"], self.p.get("password") or "")
        self.s.verify = bool(self.p.get("verify_tls", True))
        self.base = self.p["url"].rstrip("/") + "/"

    def close(self):
        self.s.close()

    def _req(self, method, url, ok=(200, 201, 204, 207), **kw):
        """Anfrage mit Zeitgrenze. Weiterleitungen werden nicht verfolgt, damit Zugangsdaten nicht bei einem
        anderen Server landen."""
        r = self.s.request(method, url, timeout=(CONNECT_TIMEOUT, TIMEOUT), allow_redirects=False, stream=True, **kw)
        body, end = bytearray(), time.monotonic() + 300
        try:   # selbst lesen: Der Server bestimmt sonst Länge und Dauer der Antwort
            for block in r.iter_content(65536):
                body += block
                if len(body) > WEBDAV_ANSWER_MAX or time.monotonic() > end:
                    raise RemoteError("WebDAV: Antwort zu groß oder zu langsam")
        finally:
            r.close()
        r._content = bytes(body)
        if r.status_code not in ok:
            hint = {301: " (Weiterleitung – Adresse genau so wie im Browser, ggf. mit https://)", 302: " (Weiterleitung – Adresse prüfen)",
                    401: " (Benutzer/Passwort falsch)", 403: " (keine Berechtigung)", 404: " (Ordner nicht gefunden)",
                    409: " (übergeordneter Ordner fehlt)", 507: " (Speicher voll)"}.get(r.status_code, "")
            raise RemoteError(f"WebDAV {method}: HTTP {r.status_code}{hint}")
        return r

    def ensure_dir(self):
        """Ordner anlegen, falls er fehlt; der übergeordnete muss vorhanden sein."""
        r = self._req("PROPFIND", self.base, ok=(207, 404), headers={"Depth": "0"})
        if r.status_code == 404:
            self._req("MKCOL", self.base, ok=(201,))

    def list(self):
        from defusedxml import ElementTree as ET
        r = self._req("PROPFIND", self.base, ok=(207,), headers={"Depth": "1", "Content-Type": "application/xml"},
                      data=b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/></d:prop></d:propfind>')
        out = []
        for href in ET.fromstring(r.content).iter("{DAV:}href"):
            name = unquote((href.text or "").rstrip("/").rsplit("/", 1)[-1])
            if name:
                out.append(name)
        return out

    def put(self, name, data):
        self._req("PUT", self.base + quote(name), data=data, headers={"Content-Type": "application/octet-stream"})

    def delete(self, name):
        self._req("DELETE", self.base + quote(name), ok=(200, 204, 404))

    def where(self):
        return self.base


_CLASSES = {"smb": _SMB, "s3": _S3, "webdav": _WebDAV}


def _target(c: dict) -> _Target:
    """Ziel-Objekt passend zur eingestellten Art."""
    return _CLASSES[c["type"]](c["params"])


def _err_text(e: Exception, c: dict) -> str:
    """Fehlermeldung ohne Geheimnisse (Passwort, Schlüssel, Passphrase)."""
    s = str(e) or e.__class__.__name__
    secrets = [v for k, v in c["params"].items() if k in _pw_fields(c["type"]) and v] + [passphrase(c)]
    for v in secrets:
        if v and len(v) >= 3:
            s = s.replace(v, "***")
    return s[:500]


# ---------- Abgleich ----------
def _sort_key(n):
    m = REMOTE_RX.fullmatch(n)
    return (m.group(2), int((m.group(3) or "-1")[1:])) if m else ("", 0)


def sync(c: dict | None = None) -> dict:
    """Fehlende Sicherungen hochladen, alte automatische am Ziel löschen."""
    c = c or cfg()
    if not c.get("enabled"):
        raise RemoteError("Zusätzliches Sicherungsziel ist ausgeschaltet")
    pw = passphrase(c) if c["encrypt"] else ""
    if c["encrypt"] and len(pw) < MIN_PASS:
        raise RemoteError("Passphrase für die Verschlüsselung fehlt oder ist zu kurz")
    if not _lock.acquire(timeout=5):
        raise RemoteError("Übertragung läuft bereits")
    try:
        t = _target(c)
        sent = deleted = 0
        try:
            t.open()
            t.ensure_dir()
            remote = {n for n in t.list() if REMOTE_RX.fullmatch(n)}
            local = backup.list_backups()
            want = [b for b in local if b["kind"] == "auto"][:c["keep"]] + \
                   [b for b in local if b["kind"] in UPLOAD_KINDS and b["kind"] != "auto"]
            for b in sorted(want, key=lambda b: b["created"]):
                rname = b["name"] + (".zip" if c["encrypt"] else "")
                if rname in remote:
                    continue
                try:
                    with open(os.path.join(backup.backup_dir(), b["name"]), "rb") as f:
                        data = f.read()
                except FileNotFoundError:
                    continue        # inzwischen lokal gelöscht
                if c["encrypt"]:
                    data = encrypt(b["name"], data, pw)
                t.put(rname, data)
                remote.add(rname)
                sent += 1
                log.info("Sicherung übertragen: %s", rname)
            autos = sorted((n for n in remote if n.startswith("auto-")), key=_sort_key, reverse=True)
            for n in autos[c["keep"]:]:
                t.delete(n)
                remote.discard(n)
                deleted += 1
                log.info("Alte Sicherung am Ziel gelöscht: %s", n)
        except Exception as e:
            msg = _err_text(e, c)
            _state.update(last_error=f"{time.strftime('%Y-%m-%d %H:%M')}: {msg}", fails=_state["fails"] + 1)
            log.warning("Zusätzliches Sicherungsziel: %s", msg)
            raise RemoteError(msg) from None
        finally:
            t.close()
    finally:
        _lock.release()
    _state.update(last_ok=int(time.time()), last_error="", fails=0, sent=sent, deleted=deleted, remote_count=len(remote))
    return {"sent": sent, "deleted": deleted, "remote_count": len(remote)}


def test(new: dict) -> dict:
    """Ziel mit den Formularwerten prüfen: Ordner anlegen, Testdatei schreiben, auflisten, löschen."""
    c = merged(new)
    t = _target(c)
    step = "Verbinden"
    try:
        t.open()
        step = "Ordner prüfen/anlegen"
        t.ensure_dir()
        step = "Testdatei schreiben"
        t.put(TEST_NAME, b"datacollector")
        step = "Ordner auflisten"
        names = t.list()
        if TEST_NAME not in names:
            raise RemoteError("Testdatei nach dem Schreiben nicht gefunden")
        step = "Testdatei löschen"
        t.delete(TEST_NAME)
    except Exception as e:
        return {"ok": False, "result": f"{step}: {_err_text(e, c)}"}
    finally:
        t.close()
    n = sum(1 for x in names if REMOTE_RX.fullmatch(x))
    return {"ok": True, "result": f"Ziel erreichbar und beschreibbar ({t.where()}), {n} Sicherungen vorhanden"}


# ---------- Hintergrund ----------
def _on_created(name: str, kind: str):
    if kind in UPLOAD_KINDS and cfg().get("enabled"):
        _kick.set()


def _loop():
    """Abgleich nach jeder neuen Sicherung (_kick) und nach einem Fehler mit wachsender Pause."""
    _stop.wait(30)                     # nach dem Start einmal abgleichen (Nachholen)
    _kick.set()
    while not _stop.is_set():
        fails = _state["fails"]
        wait = None if not fails else (RETRY_S[fails - 1] if fails <= len(RETRY_S) else 3600)
        _kick.wait(wait)
        if _stop.is_set():
            break
        _kick.clear()
        if not cfg().get("enabled"):
            _state.update(last_error="", fails=0)
            continue
        try:
            sync()
        except Exception:
            pass                       # steht in _state und im Protokoll


def last_error() -> str:
    """Letzter Fehler für die Überwachung, leer wenn das Ziel ausgeschaltet ist."""
    return _state["last_error"] if cfg().get("enabled") else ""


def state() -> dict:
    return {k: v for k, v in _state.items()}


def start():
    """Thread starten und auf neue Sicherungen lauschen."""
    global _thread
    if not any(f is _on_created for f in backup.listeners):
        backup.listeners.append(_on_created)
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="backup-remote", daemon=True)
    _thread.start()


def stop():
    _stop.set()
    _kick.set()
