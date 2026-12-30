"""Gemeinsame HTTP-Hilfen für HTTP/REST, Shelly, Tasmota, Home Assistant, IP-Symcon."""
from __future__ import annotations

import json
import re
import time
from urllib.parse import urlsplit

from .mqtt import MAX_PATH, _leaves, convert, json_path

MAX_BROWSE = 3000
MAX_RESPONSE = 32 * 1048576   # größte Antwort, entpackt; Home Assistant liefert alle Zustände auf einmal (einige MB)
_DEFAULT_PORT = {"http": 80, "https": 443}


def _new_session_class():
    """Sitzungsklasse erst beim ersten Gebrauch bauen, damit requests nicht schon beim Programmstart geladen
    wird."""
    import requests
    from requests.adapters import HTTPAdapter
    from requests.hooks import default_hooks

    class _Adapter(HTTPAdapter):
        """Liest jede Antwort selbst und bricht bei Überlänge oder zu langer Dauer ab. Der Timeout von requests gilt nur
        je Netzwerkpaket: Ein Gerät, das endlos sendet, füllte sonst den Speicher. Hier statt beim Aufrufer, damit die
        Grenze auch für Weiterleitungen und die 401 vor der Digest-Anmeldung gilt."""

        def send(self, request, stream=False, timeout=None, **kw):
            r = super().send(request, stream=True, timeout=timeout, **kw)
            limit = timeout[1] if isinstance(timeout, tuple) else timeout
            until = time.monotonic() + max(30.0, 3 * (limit or 10))
            buf = bytearray()
            try:
                for chunk in r.iter_content(65536):
                    buf += chunk
                    if len(buf) > MAX_RESPONSE:
                        raise ConnectionError(f"Antwort zu groß (mehr als {MAX_RESPONSE // 1048576} MB)")
                    if time.monotonic() > until:
                        raise TimeoutError("Antwort dauert zu lange")
            except BaseException:
                r.close()
                raise
            r._content = bytes(buf)
            return r

    class _Session(requests.Session):
        """requests.Session, die bei einer Weiterleitung auf einen anderen Host (oder https -> http) neben
        "Authorization" auch die eigenen Zusatz-Header (X-Api-Key …) entfernt. requests selbst entfernt nur
        "Authorization"; http -> https auf demselben Host (Standard-Ports) behält alles."""
        secret_headers: tuple = ()

        def __init__(self):
            super().__init__()
            self.mount("http://", _Adapter())
            self.mount("https://", _Adapter())

        def rebuild_auth(self, prepared_request, response):
            super().rebuild_auth(prepared_request, response)
            if self.should_strip_auth(response.request.url, prepared_request.url):
                for k in self.secret_headers:
                    prepared_request.headers.pop(k, None)
                prepared_request.hooks = default_hooks()   # Digest beantwortet sonst die 401 des fremden Hosts

    return _Session


_SESSION_CLS = None


def _session_cls():
    global _SESSION_CLS
    if _SESSION_CLS is None:
        _SESSION_CLS = _new_session_class()
    return _SESSION_CLS


def session(params: dict, auth_mode: str | None = None):
    """HTTP-Sitzung mit Anmeldung, Zusatz-Headern und TLS-Einstellung aus den Verbindungsparametern."""
    from requests.auth import HTTPBasicAuth, HTTPDigestAuth
    s = _session_cls()()
    s.verify = params.get("verify_tls", "ja") != "nein"
    mode = auth_mode or params.get("auth") or "keine"
    user, pw = params.get("username") or "", params.get("password") or ""
    if mode == "Basic" and user:
        s.auth = HTTPBasicAuth(user, pw)
    elif mode == "Digest" and user:
        s.auth = HTTPDigestAuth(user, pw)
    elif mode == "Bearer-Token" and params.get("token"):
        s.headers["Authorization"] = f"Bearer {params['token']}"
    for line in str(params.get("headers") or "").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            if k.strip().lower() in ("x-forwarded-for", "x-forwarded-proto", "forwarded"):
                # Der Collector glaubt diesen Angaben von der eigenen Maschine: Über eine Verbindung zu sich selbst
                # ließe sich sonst die Absenderadresse für Sperren und Protokoll fälschen.
                raise ValueError(f"Header „{k.strip()}“ ist nicht erlaubt")
            s.headers[k.strip()] = v.strip()
            s.secret_headers += (k.strip(),)
    return s


def anon_session(params: dict):
    """Sitzung ohne Anmeldung, Zusatz-Header und Cookies der Verbindung (für fremde Hosts und Geräte ohne Anmeldung),
    TLS-Prüfung wie dort."""
    s = _session_cls()()
    s.verify = params.get("verify_tls", "ja") != "nein"
    return s


def _origin(url: str):
    """Schema, Host und Port einer Adresse, um „gleicher Server“ zu prüfen."""
    p = urlsplit(url)
    scheme = p.scheme.lower()
    try:
        port = p.port
    except ValueError:
        port = None
    return scheme, (p.hostname or "").lower(), port or _DEFAULT_PORT.get(scheme)


def _unambiguous(url: str) -> bool:
    """Sehen urlsplit und requests (urllib3) denselben Host? Bei „http://fremd\\@host/“ liest urlsplit „host“,
    requests verbindet aber zu „fremd“."""
    from urllib3.util import parse_url
    try:
        if re.search(r"[\x00-\x1f]", url) or re.search(r"[\\ ]", urlsplit(url).netloc):
            return False
        return (parse_url(url).host or "").strip("[]").lower() == _origin(url)[1]
    except ValueError:
        return False


def same_origin(base: str, url: str) -> bool:
    """url gehört zum Ursprung von base (Schema, Host, Port). http -> https auf demselben Host mit
    Standard-Ports (80 -> 443) zählt dazu, https -> http (Downgrade) nicht. Im Zweifel nein: Dann geht die Anfrage
    ohne Zugangsdaten hinaus."""
    if url != base and not url.startswith(base.rstrip("/") + "/") and not _unambiguous(url):
        return False
    sa, ha, pa = _origin(base)
    sb, hb, pb = _origin(url)
    if not ha or ha != hb:
        return False
    if sa == sb:
        return pa == pb
    return (sa, pa, sb, pb) == ("http", 80, "https", 443)


def get_json(sess, url, timeout, method="GET", body=None):
    """Adresse abrufen, JSON oder ersatzweise Text zurückgeben. Fehlermeldungen zeigen die Adresse ohne
    Abfrageteil."""
    shown = url.split("?", 1)[0]  # Abfrageteil kann Passwörter enthalten (Tasmota)
    r = sess.request(method, url, timeout=timeout, data=body.encode() if isinstance(body, str) and body else None)
    if r.status_code == 401:
        raise PermissionError(f"HTTP 401 – Anmeldung abgelehnt ({shown})")
    if r.status_code >= 400:
        raise ConnectionError(f"HTTP {r.status_code} {r.reason} ({shown})")
    try:
        return r.json()
    except ValueError:
        return r.text.strip()


def extract(doc, path: str, dtype: str):
    """Wert über den JSON-Pfad holen und in den gewünschten Datentyp wandeln."""
    val = json_path(doc, path) if path else doc
    if isinstance(val, (dict, list)) and not path:
        raise ValueError("Antwort ist JSON – bitte JSON-Pfad angeben")
    return convert(val, dtype)


def leaves_items(doc, make_params, prefix_label=""):
    """Alle Einzelwerte eines JSON-Dokuments als Einträge für die Variablensuche."""
    items = []
    if isinstance(doc, (dict, list)):
        for path, val in _leaves(doc):
            if len(path) > MAX_PATH:
                continue
            if isinstance(val, (int, float, bool)) or (isinstance(val, str) and len(val) < 60):
                items.append({"name": path.replace("[", "_").replace("]", "").replace(":", "_"),
                              "label": f"{prefix_label}{path}", "info": str(val)[:40], "params": make_params(path)})
            if len(items) >= MAX_BROWSE:
                break
    return items


__all__ = ["session", "anon_session", "same_origin", "get_json", "extract", "leaves_items", "json"]
