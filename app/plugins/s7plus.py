"""Siemens S7-1200 / S7-1200 G2 / S7-1500 über S7CommPlus (Bibliothek: s7commplus).

Unterstützt symbolische Adressen ("Daten.Temperatur", auch in optimierten DBs)
und absolute Adressen (DB1.DBD0, MW10, ...). Bei der S7-1200 G2 ist sichere
PG/HMI-Kommunikation Pflicht, daher steht TLS standardmäßig auf "auto".
"""
from __future__ import annotations

import dataclasses
import logging
import re
import threading
import time

from .base import ConnectionPlugin, Field, safe_path, timeout_s
from . import _s7common as s7c

log = logging.getLogger(__name__)

RELOAD_MIN_S = 60       # Neuladen nach Lesefehlern höchstens so oft (eine wirklich kaputte Variable: keine Dauerschleife)
MANUAL_RELOAD_MIN_S = 10   # Neuladen per Button/API/MCP höchstens so oft (jedes Laden fragt alle Bausteine ab)


class S7PlusPlugin(ConnectionPlugin):
    """S7-1200/1500 über S7CommPlus: symbolischer Zugriff, auch auf optimierte Bausteine, ohne
    PUT/GET-Freigabe."""

    type_id = "s7plus"
    label = "Siemens S7 (S7CommPlus)"
    description = ("S7-1200 (auch G2) und S7-1500 über S7CommPlus. Symbolischer Zugriff auch auf "
                   "optimierte Bausteine. PUT/GET muss dafür nicht freigegeben sein.")
    supports_browse = True
    supports_reload = True
    connection_fields = [
        Field("host", "IP-Adresse der SPS", required=True),
        Field("port", "Port", "number", 102),
        Field("tls", "TLS", "select", "auto", options=["auto", "an", "aus"],
              help="S7-1200 G2: 'auto' oder 'an'. Ältere 1200 ohne TLS: 'aus'."),
        Field("tls_ca", "CA-/SPS-Zertifikat (PEM-Pfad im Container)", help="Optional, im Datenordner. Leer = Zertifikat wird beim ersten Verbinden gemerkt und danach geprüft (Trust on first use)."),
        Field("tls_fingerprint", "Zertifikat-Fingerprint (SHA-256)", help="Optional statt CA-Datei."),
        Field("password", "Passwort Zugriffsschutz / Legitimation", "password",
              help="Nur wenn in der CPU ein Schutzlevel mit Passwort aktiv ist."),
        Field("username", "Benutzername (Benutzerverwaltung)", help="Nur bei G2 mit lokaler Benutzerverwaltung."),
        Field("timeout", "Timeout (s)", "number", 5),
        Field("program_check_s", "Programmänderung prüfen alle (s)", "number", 30,
              help="Erkennt einen Download in die SPS und lädt die Symboltabelle neu, damit symbolische Adressen "
                   "nicht auf eine verschobene Variable zeigen. 0 = aus (nicht empfohlen)."),
        Field("catalog_refresh_s", "Symboltabelle zyklisch neu laden (s)", "number", 900,
              help="Fängt Adressänderungen nach einem Download ab, die die Prüfung auf Programmänderung nicht "
                   "erkennt (z. B. geänderter FB einer Multiinstanz). Mindestens 60 s, 0 = aus."),
    ]
    variable_fields = [
        Field("address", "Adresse", required=True,
              help="Symbolisch: Datenbaustein.Variable (z. B. PV_Daten.Leistung) – oder absolut: DB1.DBD0, MW10, M0.1"),
        Field("datatype", "Datentyp (nur absolut)", "select", "auto", options=s7c.DATATYPE_NAMES),
    ]

    _lock = threading.Lock()

    def __init__(self, params):
        super().__init__(params)
        self.client = None
        self._last_check = 0.0
        self._last_reload = 0.0          # letztes Neuladen nach Lesefehlern (Mindestabstand)
        self._last_full = time.monotonic()   # letztes zyklisches Neuladen
        self._reload_pending = False     # von außen angefordert (Oberfläche/MCP), erledigt der Lese-Thread
        self._raw_warned: set[str] = set()

    def connect(self):
        p = self.params
        tls = {"auto": "auto", "an": True, "aus": False}.get(str(p.get("tls", "auto")), "auto")
        c = _client_class()()
        # Unbekannter Name (z. B. neue Variable nach einem Download): einmal auf Programmänderung prüfen
        c.auto_refresh_tags = True
        kwargs = dict(port=int(p.get("port") or 102), use_tls=tls,
                      timeout=timeout_s(p, 5))
        if p.get("tls_ca"):
            kwargs["tls_ca"] = safe_path(p["tls_ca"])
        if p.get("tls_fingerprint"):
            kwargs["tls_cert_fingerprint"] = p["tls_fingerprint"]
        if p.get("password") and not p.get("username"):
            kwargs["password"] = p["password"]
        tofu = not p.get("tls_ca") and not p.get("tls_fingerprint")
        known = self._known_fingerprint(p) if tofu else ""
        if known:
            # Gemerktes Zertifikat schon beim Verbinden prüfen lassen: connect() meldet sich mit dem Passwort an,
            # ein Vergleich danach käme zu spät. Gilt auch, wenn die Bibliothek selbst neu verbindet.
            if tls is False:
                raise self._cert_error(known, "")
            kwargs["tls_cert_fingerprint"] = known
        try:
            c.connect(p["host"], **kwargs)
        except Exception as e:
            if not known:
                raise
            from s7commplus.error import S7CertificateError, S7TlsHandshakeError
            if isinstance(e, S7CertificateError):
                raise self._cert_error(known, self._presented(e)) from e
            if isinstance(e, S7TlsHandshakeError):
                raise ConnectionError(f"{self._cert_error(known, '')} ({e})") from e
            raise
        if tofu:
            self._trust_on_first_use(c, p)
        if p.get("password") and p.get("username"):
            c.authenticate(p["password"], username=p["username"])
        self.client = c
        self._last_check = self._last_full = time.monotonic()

    @staticmethod
    def _tofu_key(p) -> str:
        """Schlüssel der SPS in der Liste der gemerkten Zertifikate."""
        return f"{p['host']}:{int(p.get('port') or 102)}"

    @classmethod
    def _known_fingerprint(cls, p) -> str:
        """Beim ersten Verbinden gemerkter Fingerprint, leer = noch keiner."""
        from .. import store
        return (store.get_setting("s7_tofu", {}) or {}).get(cls._tofu_key(p)) or ""

    @staticmethod
    def _presented(e) -> str:
        """Fingerprint aus der Fehlermeldung der Bibliothek (nach der Ablehnung ist er sonst nicht mehr abrufbar)."""
        m = re.search(r"got ([0-9a-f]{64})", str(e))
        return m.group(1) if m else "unbekannt"

    @staticmethod
    def _cert_error(known: str, fp: str) -> ConnectionError:
        """Meldung bei abweichendem (fp) oder fehlendem Zertifikat (fp leer)."""
        return ConnectionError(
            ("Die SPS meldet sich ohne TLS, beim ersten Verbinden lief TLS. " if not fp else
             "Das TLS-Zertifikat der SPS hat sich geändert (möglicher Angriff oder neue SPS/Firmware). ")
            + f"Gemerkt: {known}" + (f", jetzt: {fp}" if fp else "")
            + ". Wenn die Änderung gewollt ist, den neuen Fingerprint im Feld „Zertifikat-Fingerprint“ eintragen.")

    @classmethod
    def _trust_on_first_use(cls, c, p):
        """Ohne CA/Fingerprint: Zertifikat beim ersten Verbinden merken, danach Abweichungen ablehnen."""
        from .. import store
        try:
            fp = c.peer_certificate_fingerprint()
        except Exception:
            fp = None
        fp = fp.hex() if fp else ""
        key = cls._tofu_key(p)
        known = store.get_setting("s7_tofu", {}) or {}
        if key not in known:
            if fp:
                known[key] = fp
                store.set_setting("s7_tofu", known)
            return
        if known[key] != fp:
            try:
                c.disconnect()
            except Exception:
                pass
            raise cls._cert_error(known[key], fp)

    def disconnect(self):
        if self.client is not None:
            try:
                self.client.disconnect()
            except Exception:
                pass
            self.client = None

    def _read_abs(self, area, db, start, size):
        """Bytes aus einem Bereich lesen; nur für absolute Adressen (nicht optimierte Bausteine, Merker,
        E/A)."""
        if area == "DB":
            return self.client.db_read(db, start, size)
        from s7commplus.protocol import Ids
        rid = {"M": Ids.NATIVE_THE_M_AREA_RID, "I": Ids.NATIVE_THE_I_AREA_RID,
               "Q": Ids.NATIVE_THE_Q_AREA_RID}[area]
        return self.client.read_area(rid, start, size)

    def request_reload(self):
        """Neuladen der Symboltabelle anfordern (aus einem anderen Thread). Erledigt read() im Lese-Thread, damit
        nicht zwei Threads gleichzeitig über dieselbe Sitzung mit der SPS sprechen."""
        self._reload_pending = True

    def _reload_symbols(self, reason: str, force: bool = False) -> bool:
        """Symboltabelle vollständig neu laden. True, wenn neu geladen wurde.

        Ist die Verbindung weg, geht der Fehler weiter (Worker verbindet neu), sonst nur Warnung."""
        now = time.monotonic()
        if not force and now - self._last_reload < RELOAD_MIN_S:
            return False
        self._last_reload = now
        self.loading = True
        try:
            self.client.refresh_tag_catalog()
        except Exception as e:
            if not self.client.connected:
                raise
            log.warning("S7CommPlus %s: Symboltabelle konnte nicht neu geladen werden (%s): %s",
                        self.params.get("host"), reason, e)
            return False
        finally:
            self.loading = False
        self._raw_warned.clear()
        # Planmäßig (zyklisch, manuell) nur INFO: Die Diagnose zeigt die letzten Warnungen, echte gingen sonst unter.
        # Nach einem Lesefehler bleibt es eine Warnung.
        log.log(logging.INFO if force else logging.WARNING, "S7CommPlus %s: Symboltabelle neu geladen (%s, %.1f s)",
                self.params.get("host"), reason, time.monotonic() - now)
        return True

    def _check_program(self):
        """Nach einem Download in die SPS die Symboltabelle neu laden (sonst falsche Werte ohne Fehler).

        Gelesen wird mit SymbolCRC 0, die SPS prüft also nicht, ob die gemerkte Adresse noch dieselbe
        Variable meint. Kostet je Prüfung 1 + Anzahl DBs kleine Anfragen."""
        try:
            every = float(self.params.get("program_check_s", 30) or 0)
        except (TypeError, ValueError):
            every = 30.0
        now = time.monotonic()
        if every <= 0 or now - self._last_check < max(every, 5.0):
            return
        self._last_check = now
        self.loading = True   # nach einem Download wird dabei die ganze Symboltabelle geladen
        try:
            if self.client.refresh_caches_if_program_changed():
                log.warning("S7CommPlus %s: SPS-Programm wurde geändert (Download), Symboltabelle neu geladen",
                            self.params.get("host"))
        except Exception as e:
            if not self.client.connected:
                raise
            log.warning("S7CommPlus %s: Prüfung auf Programmänderung fehlgeschlagen: %s", self.params.get("host"), e)
        finally:
            self.loading = False

    def _check_reload(self):
        """Angefordertes und zyklisches Neuladen. Die Programmänderungs-Prüfung sieht nicht jede Änderung (z. B.
        geänderter FB einer Multiinstanz: der Instanz-DB behält Name, Nummer und Zeitstempel). Liegt an der
        verschobenen Adresse ein Wert gleicher Größe, gibt es keinen Fehler, nur einen falschen Wert – das fängt
        nur ein vollständiges Neuladen ab."""
        now = time.monotonic()
        if self._reload_pending:
            self._reload_pending = False
            if now - self._last_reload < MANUAL_RELOAD_MIN_S:   # gerade erst geladen: nicht erneut (Last auf der SPS)
                log.info("S7CommPlus %s: Neuladen angefordert, Symboltabelle ist erst %.0f s alt - übersprungen",
                         self.params.get("host"), now - self._last_reload)
                return
            self._last_full = now
            self._reload_symbols("manuell", force=True)
            return
        try:
            full = float(self.params.get("catalog_refresh_s", 900) or 0)
        except (TypeError, ValueError):
            full = 900.0
        if full > 0 and now - self._last_full >= max(full, 60.0):
            self._last_full = now
            self._reload_symbols("zyklisch", force=True)

    @staticmethod
    def _stale_hint(r) -> bool:
        """Lesefehler, der auf eine veraltete Symboltabelle deutet (Rohdaten falscher Länge, SPS meldet „read
        failed“). Ein unbekannter Name (KeyError, z. B. Tippfehler) gehört nicht dazu."""
        return isinstance(r, Exception) and not isinstance(r, KeyError)

    def _raise_if_lost(self, e):
        """Verbindung weg: Fehler weitergeben, damit der Worker neu verbindet. client.connected allein reicht nicht,
        es bleibt True, wenn die SPS die TCP-Verbindung schließt (s7commplus 0.10.0)."""
        if s7c.connection_lost(e) or not self.client.connected:
            raise ConnectionError(f"Verbindung zur SPS verloren: {e}") from e

    def _read_one(self, name):
        """Ein Symbol einzeln lesen, Fehler als Rückgabe; bei unbekanntem Namen mit Hinweis auf ähnliche."""
        try:
            return self._value(name, self.client.read_value(name))
        except KeyError:
            return KeyError(_unknown(name, self._catalog_names()))
        except Exception as e:
            self._raise_if_lost(e)
            return e

    def _value(self, address, val):
        """Rohbytes (Datentyp ohne Umwandlung oder falsche Länge) nicht als Text in die DB schreiben."""
        if not isinstance(val, (bytes, bytearray)):
            return val
        try:
            dtype = self.client.resolve_tag(address).softdatatype
            dtype = getattr(dtype, "name", dtype)
        except Exception:
            dtype = "?"
        msg = (f"Datentyp {dtype} nicht lesbar ({len(val)} Byte Rohdaten). Andere Variable wählen oder "
               f"„Symbole neu laden“, falls die SPS gerade geladen wurde")
        if address not in self._raw_warned:
            self._raw_warned.add(address)
            log.warning("S7CommPlus %s: %s: %s", self.params.get("host"), address, msg)
        return ValueError(msg)

    def read(self, variables):
        """Symbole gesammelt lesen, absolute Adressen gruppiert nach Bereich."""
        symbolic = [v for v in variables if not s7c.is_absolute(v["address"])]
        absolute = [v for v in variables if s7c.is_absolute(v["address"])]
        results = {}
        if symbolic:
            self._check_program()
            self._check_reload()
            names = [s7c.fix_symbolic(v["address"]) for v in symbolic]
            try:
                values = self.client.read_values(names)
                for v, name, val in zip(symbolic, names, values):
                    results[v["id"]] = self._value(name, val)
            except Exception as batch_err:
                # Fallback: einzeln lesen, damit ein Tippfehler nicht alles blockiert
                self._raise_if_lost(batch_err)
                for v, name in zip(symbolic, names):
                    results[v["id"]] = self._read_one(name)
                log.debug("Batch-Lesen fehlgeschlagen: %s", batch_err)
            # Nach einem Download zeigen gemerkte Adressen ins Leere: einmal neu laden, nur die Betroffenen neu lesen
            suspect = [(v, n) for v, n in zip(symbolic, names) if self._stale_hint(results.get(v["id"]))]
            if suspect and self._reload_symbols(f"{len(suspect)} Variable(n) mit Lesefehler"):
                for v, name in suspect:
                    results[v["id"]] = self._read_one(name)
        if absolute:
            results.update(s7c.read_grouped(absolute, self._read_abs))
        return results

    def _catalog_names(self) -> list[str]:
        """Bekannte Symbolnamen für Vorschläge bei Tippfehlern. Greift auf ein internes Feld der Bibliothek
        zu, daher abgesichert."""
        try:
            return [t.name for t in (self.client._symbol_catalog or [])]
        except Exception:
            return []

    def check_variables(self, params_list):
        """Symbolische Adressen gegen die Symboltabelle der SPS prüfen (beim Anlegen, z. B. über MCP)."""
        names = set()
        try:
            names = {t.name for t in self.client.refresh_tag_catalog()}
        except Exception as e:
            raise ConnectionError(f"Symboltabelle nicht lesbar: {e}") from e
        out = {}
        for i, p in enumerate(params_list):
            addr = str((p or {}).get("address") or "").strip()
            if not addr or s7c.is_absolute(addr):
                continue
            a = s7c.fix_symbolic(addr)
            if a in names or any(n.startswith(a + ".") or n.startswith(a + "[") for n in names):
                continue
            out[i] = _unknown(a, names)
        return out

    def browse(self):
        out = []
        for item in self.client.browse():
            name = item.get("name")
            out.append({"name": name, "label": name, "info": str(item.get("data_type", "")),
                        "params": {"address": name, "datatype": "auto"}})
        return out

    def info(self):
        """Verbindungsdaten für die Oberfläche; was die CPU nicht liefert, fehlt."""
        c = self.client
        d = {}
        for attr in ("tls_active", "protocol_version", "protection_level"):
            try:
                d[attr] = str(getattr(c, attr))
            except Exception:
                pass
        try:
            d["device"] = str(c.device_info)
        except Exception:
            pass
        return d


def _unknown(name: str, names) -> str:
    """Meldung für eine unbekannte Adresse, mit Hinweis auf Groß-/Kleinschreibung."""
    low = name.casefold()
    near = next((n for n in names if n.casefold() == low), None)
    msg = f"Unbekannte Adresse '{name}' (nicht in der Symboltabelle der SPS)"
    if near:
        msg += f" – gemeint ist vermutlich '{near}' (Groß-/Kleinschreibung beachten)"
    elif any(0x80 <= ord(ch) <= 0x9F for ch in name) or "Ã" in name:
        msg += " – Adresse enthält falsch dekodierte Umlaute, bitte neu über „Durchsuchen“ übernehmen"
    return msg


_CLIENT_CLS = None


def _client_class():
    """s7commplus-Client mit reparierten Bausteinnamen (Umlaute, siehe _s7common.fix_mojibake).

    Die Bibliothek dekodiert Bausteinnamen ohne Null-Byte als Latin-1, die S7-1200 schickt UTF-8. Der Fix sitzt
    an list_datablocks(), damit Durchsuchen, Symboltabelle und Erkennung der Programmänderung dieselben (richtigen)
    Namen sehen."""
    global _CLIENT_CLS
    if _CLIENT_CLS is None:
        from s7commplus import Client

        class _Client(Client):
            def list_datablocks(self):
                out = []
                for b in super().list_datablocks():
                    fixed = s7c.fix_mojibake(b.name)
                    out.append(dataclasses.replace(b, name=fixed) if fixed != b.name else b)
                return out

        _CLIENT_CLS = _Client
    return _CLIENT_CLS
