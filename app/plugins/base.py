"""Basis für Verbindungs-Plugins.

Ein neuer Verbindungstyp = eine neue Datei in app/plugins/ mit einer Klasse,
die von ConnectionPlugin erbt. Sie wird beim Start automatisch gefunden.
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass
class Field:
    """Beschreibt ein Eingabefeld, aus dem die WebUI das Formular baut."""
    key: str
    label: str
    type: str = "text"          # text | number | password | bool | select
    default: Any = None
    required: bool = False
    options: list[str] = field(default_factory=list)
    help: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class ConnectionPlugin(ABC):
    """Schnittstelle, die jeder Verbindungstyp erfüllt. Ablauf im Worker: connect(), dann zyklisch read(),
    bei einer Ausnahme disconnect() und neuer Versuch. browse(), info() und check_variables() sind
    freiwillig."""

    #: eindeutiger Schlüssel, z. B. "s7plus"
    type_id: str = ""
    #: Anzeigename in der WebUI
    label: str = ""
    description: str = ""
    #: Parameter der Verbindung (IP, Port, ...)
    connection_fields: list[Field] = []
    #: Parameter einer Variable (Adresse, Datentyp, ...)
    variable_fields: list[Field] = []
    #: kann das Plugin Variablen im Gerät suchen?
    supports_browse: bool = False
    #: kann das Plugin seine Adresstabelle im laufenden Betrieb neu laden (z. B. S7-Symbole nach Download)?
    supports_reload: bool = False

    #: True, solange read() etwas Langwieriges erledigt (z. B. Symboltabelle laden). Dann gilt es später als hängend.
    loading: bool = False

    def __init__(self, params: dict[str, Any]):
        self.params = params

    # Verbindung aufbauen. Bei Misserfolg eine Ausnahme mit verständlichem Text werfen, der Worker versucht es
    # später erneut.
    @abstractmethod
    def connect(self) -> None: ...

    # Verbindung abbauen. Muss auch nach einem halb gelungenen connect() klappen.
    @abstractmethod
    def disconnect(self) -> None: ...

    @abstractmethod
    def read(self, variables: list[dict]) -> dict[int, Any]:
        """Liest die übergebenen Variablen. Rückgabe: {variable_id: wert}.
        Pro Zyklus kommen nur die fälligen Variablen (Abfrageintervall je Variable), also nicht immer alle.
        Einzelne fehlerhafte Variablen dürfen als Exception-Objekt zurückkommen."""

    def browse(self) -> list[dict]:
        """Variablen im Gerät suchen (nur bei supports_browse). Je Eintrag name, label, info und params;
        freiwillig group, unit, scale und meter."""
        raise NotImplementedError

    def info(self) -> dict:
        """Angaben zum Gerät für die Oberfläche, z. B. Modell oder Firmware."""
        return {}

    def request_reload(self) -> None:
        """Neuladen der Adress-/Symboltabelle anfordern (nur bei supports_reload). Wird aus einem anderen Thread
        aufgerufen: nur vormerken, das Plugin erledigt es beim nächsten read()."""

    def check_variables(self, params_list: list[dict]) -> dict[int, str] | None:
        """Adressen gegen das Gerät prüfen (verbunden). Rückgabe {Index in params_list: Fehlertext} oder None,
        wenn das Plugin nicht prüfen kann. Wird beim Anlegen über MCP genutzt."""
        return None

    @classmethod
    def validate_variable(cls, params: dict) -> None:
        """Variablen-Parameter beim Speichern prüfen; ValueError mit verständlicher Meldung bei Fehlern."""

    @classmethod
    def fixed_cycle(cls, params: dict) -> bool:
        """Liefert jede Abfrage einen Wert? False, wenn Werte nur kommen, sobald das Gerät etwas sendet. Dann ist eine Pause
        in der Aufzeichnung kein Zeichen für einen Ausfall."""
        return True

    #: für den Verbindungstest: Transport und Standard-Port, falls die Verbindung kein Port-Feld hat
    transport: str = "tcp"      # tcp | udp
    default_port: int | None = None

    def endpoint(self) -> dict | None:
        """Wohin die Verbindung geht, für den Verbindungstest (DNS, Ping, Port).

        Rückgabe {"host", "port", "transport"}, {"serial": "/dev/ttyUSB0"} oder None (kein Netzwerk,
        z. B. Simulator). Eigene Plugins können das überschreiben."""
        from urllib.parse import urlsplit
        p = self.params or {}
        for key in ("url", "base_url", "endpoint"):
            raw = str(p.get(key) or "").strip()
            if raw:
                u = urlsplit(raw if "://" in raw else "http://" + raw)
                scheme_port = {"http": 80, "https": 443, "opc.tcp": 4840, "mqtt": 1883, "mqtts": 8883}
                try:
                    port = u.port
                except ValueError:
                    port = None
                return {"host": u.hostname or "", "port": port or scheme_port.get(u.scheme, self.default_port),
                        "transport": self.transport}
        host = str(p.get("host") or "").strip()
        if not host:
            return None
        port = p.get("port")
        if "://" in host or (host.count(":") == 1 and host.rsplit(":", 1)[1].isdigit()):
            # URL oder host:port im IP-Feld (HTTP-Geräte bauen daraus ihre URL)
            u = urlsplit(host if "://" in host else "//" + host)
            try:
                port = u.port or port
            except ValueError:
                pass
            host = u.hostname or host
        if port in (None, ""):
            port = next((f.default for f in self.connection_fields if f.key == "port"), None) or self.default_port
        try:
            port = int(float(port)) if port not in (None, "") else None
        except (TypeError, ValueError):
            port = None
        return {"host": host, "port": port, "transport": self.transport}

    @classmethod
    def describe(cls) -> dict:
        """Beschreibung für die Oberfläche, die daraus die Formulare baut."""
        return {
            "type_id": cls.type_id,
            "label": cls.label,
            "description": cls.description,
            "connection_fields": [f.to_dict() for f in cls.connection_fields],
            "variable_fields": [f.to_dict() for f in cls.variable_fields],
            "supports_browse": cls.supports_browse,
            "supports_reload": cls.supports_reload,
        }


MAX_TIMEOUT_S = 60.0


def timeout_s(params: dict, default: float, hi: float = MAX_TIMEOUT_S) -> float:
    """Feld „timeout“ mit Ober- und Untergrenze. Ohne Grenze hielte ein Verbindungstest mit riesigem Timeout seinen
    Thread beliebig lange fest."""
    try:
        t = float(params.get("timeout") or default)
    except (TypeError, ValueError):
        return default
    return min(hi, max(0.1, t)) if t == t else default


# Windows: COM3, auch \\.\COM12. Linux/macOS: Gerätedatei unter /dev samt Unterordnern (/dev/serial/by-id/...).
_SERIAL_DEV = re.compile(r"(?:\\\\\.\\)?COM[0-9]{1,3}|/dev/[A-Za-z0-9_.+:@=#,\-]+(?:/[A-Za-z0-9_.+:@=#,\-]+)*", re.I)


def serial_device(name) -> str:
    """Name einer seriellen Schnittstelle prüfen; leer bleibt leer.

    pyserial nimmt statt eines Geräts auch URLs an. spy://...?file=<Pfad> überschreibt dabei eine beliebige Datei,
    socket:// und rfc2217:// öffnen Netzverbindungen. Zugelassen sind deshalb nur Gerätenamen."""
    s = str(name or "").strip()
    if s and (not _SERIAL_DEV.fullmatch(s) or ".." in s.split("/")):
        raise ValueError("Schnittstelle ungültig: nur Gerätenamen wie /dev/ttyUSB0 oder COM3, keine Adressen (URL)")
    return s


TLS_HELP = ("prefer = verschlüsselt, soweit der Server es von sich aus anbietet; require = nur verschlüsselt; "
            "verify-full = zusätzlich Zertifikat und Servername prüfen (empfohlen)")


def tls_fields() -> list:
    """Verschlüsselung für SQL Server und MariaDB/MySQL (Ziel und Quelle), Werte wie bei PostgreSQL."""
    return [Field("sslmode", "SSL", "select", "prefer", options=["prefer", "require", "verify-full"], help=TLS_HELP),
            Field("ssl_ca", "CA-Zertifikat (Datei)", help="PEM-Datei im Datenordner, nur für verify-full mit eigener CA")]


def safe_path(path: str) -> str:
    """Pfad zu einer Zertifikats-/Schlüsseldatei nur aus erlaubten Ordnern zulassen
    (Datenordner, /certs, /etc/ssl), damit über Einstellungen keine beliebigen Dateien gelesen werden."""
    import os
    p = os.path.realpath(os.path.expanduser(str(path).strip()))
    data = os.path.dirname(os.path.realpath(os.environ.get("COLLECTOR_DB", "/data/collector.db")))
    allowed = [data, "/certs", "/etc/ssl", "/usr/local/share/ca-certificates"]
    if not any(p == a or p.startswith(a.rstrip(os.sep) + os.sep) for a in allowed):
        raise ValueError(f"Zertifikatsdateien bitte in den Datenordner legen ({data})")
    if not os.path.isfile(p):
        raise ValueError(f"Datei nicht gefunden: {p}")
    return p
