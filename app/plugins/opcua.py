"""OPC UA Client (Bibliothek: asyncua).

Liest Variablen per NodeId (z. B. ns=3;s="DB_Daten"."Leistung" bei Siemens,
ns=2;i=1001 allgemein). Security: None oder Basic256Sha256 / Aes128/256 mit
Sign bzw. SignAndEncrypt. Das Client-Zertifikat wird beim ersten Bedarf
selbst erzeugt und im Datenordner abgelegt; es muss im Server ggf. einmal
als vertrauenswürdig markiert werden.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import socket
import time
from urllib.parse import urlsplit

from .base import ConnectionPlugin, Field, timeout_s

APP_URI = "urn:datacollector:client"
POLICIES = ["None", "Basic256Sha256", "Aes128_Sha256_RsaOaep", "Aes256_Sha256_RsaPss"]
MODES = ["Sign", "SignAndEncrypt"]
MAX_BROWSE = 3000
MAX_NODES, BROWSE_S = 20_000, 120   # besuchte Knoten und Dauer beim Suchen


def _cert_dir():
    """Ordner für das eigene Client-Zertifikat im Datenordner, damit der Server es nur einmal freigeben muss."""
    db = os.environ.get("COLLECTOR_DB", "/data/collector.db")
    d = os.path.join(os.path.dirname(db) or ".", "opcua")
    os.makedirs(d, exist_ok=True)
    return d


def ensure_client_cert() -> tuple[str, str]:
    """Erzeugt bei Bedarf ein selbstsigniertes Client-Zertifikat (10 Jahre)."""
    d = _cert_dir()
    cert, key = os.path.join(d, "client_cert.der"), os.path.join(d, "client_key.pem")
    if os.path.exists(cert) and os.path.exists(key):
        return cert, key
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    pk = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    host = socket.gethostname()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Datencollector"),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Datencollector")])
    now = dt.datetime.now(dt.timezone.utc)
    c = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(pk.public_key())
         .serial_number(x509.random_serial_number())
         .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=3650))
         .add_extension(x509.SubjectAlternativeName([x509.UniformResourceIdentifier(APP_URI), x509.DNSName(host)]), False)
         .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
         .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=True,
                                      data_encipherment=True, key_agreement=False, key_cert_sign=False,
                                      crl_sign=False, encipher_only=False, decipher_only=False), True)
         .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH, ExtendedKeyUsageOID.SERVER_AUTH]), False)
         .sign(pk, hashes.SHA256()))
    with open(cert, "wb") as f:
        f.write(c.public_bytes(serialization.Encoding.DER))
    with open(key, "wb") as f:
        f.write(pk.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                 serialization.NoEncryption()))
    return cert, key


def _plain(v):
    """OPC-UA-Werte in einfache Python-Typen wandeln."""
    if isinstance(v, (bool, int, float, str)) or v is None:
        return v
    if isinstance(v, dt.datetime):
        return v.isoformat()
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, (bytes, bytearray)):
        return bytes(v).hex()
    if hasattr(v, "Text"):  # LocalizedText
        return v.Text
    if hasattr(v, "__dataclass_fields__"):  # Strukturen
        return {k: _plain(getattr(v, k)) for k in v.__dataclass_fields__}
    return str(v)


TOFU_KEY = "opcua_tofu"   # Einstellung: gemerkte Server-Zertifikate


class CertChanged(ConnectionError):
    """Der Server meldet sich mit einem anderen Zertifikat als erwartet."""


class OpcUaPlugin(ConnectionPlugin):
    """OPC-UA-Client, fragt zyklisch ab (keine Abonnements)."""

    type_id = "opcua"
    label = "OPC UA"
    description = ("OPC-UA-Server, z. B. S7-1500/1200 (FW ≥ 4.4), WinCC, KEPServer, Beckhoff, B&R. "
                   "Variablen per NodeId, 'Variablen suchen' durchsucht den Adressraum.")
    supports_browse = True
    connection_fields = [
        Field("endpoint", "Endpoint-URL", required=True, help="z. B. opc.tcp://192.168.178.20:4840"),
        Field("security_policy", "Security-Policy", "select", "None", options=POLICIES),
        Field("security_mode", "Security-Modus", "select", "SignAndEncrypt", options=MODES,
              help="Nur bei Policy ≠ None. Client-Zertifikat wird automatisch erzeugt."),
        Field("tls_fingerprint", "Zertifikat-Fingerprint (SHA-256)", help="Optional, nur bei Policy ≠ None. Leer = das "
              "Zertifikat des Servers wird beim ersten Verbinden gemerkt, danach muss es gleich bleiben."),
        Field("username", "Benutzer", help="Leer = anonym"),
        Field("password", "Passwort", "password"),
        Field("browse_start", "Suchen ab NodeId", help="Leer = Objects-Ordner. z. B. ns=3;s=DataBlocksGlobal"),
        Field("timeout", "Timeout (s)", "number", 5),
    ]
    variable_fields = [
        Field("node_id", "NodeId", required=True, help='z. B. ns=3;s="DB_Daten"."Leistung" oder ns=2;i=1001'),
    ]

    def __init__(self, params):
        super().__init__(params)
        self.client = None
        self._fp = ""   # noch nicht gemerkter Fingerprint des Servers
        self._nodes: dict[str, object] = {}

    def connect(self):
        from asyncua.sync import Client
        p = self.params
        c = Client(p["endpoint"].strip(), timeout=timeout_s(p, 5))
        c.application_uri = APP_URI
        if p.get("username"):
            c.set_user(p["username"])
            c.set_password(p.get("password") or "")
        policy = p.get("security_policy") or "None"
        if policy != "None":
            cert, key = ensure_client_cert()
            c.set_security_string(f"{policy},{p.get('security_mode') or 'SignAndEncrypt'},{cert},{key}")
            c.aio_obj.certificate_validator = self._check_cert   # läuft vor der Anmeldung mit dem Passwort
        try:
            c.connect()
            self._remember_cert()
        except Exception as e:
            try:
                c.disconnect()
            except Exception:
                pass
            if isinstance(e, CertChanged):
                raise
            hint = ""
            txt = str(e)
            if "BadSecurityChecksFailed" in txt or "BadCertificate" in txt:
                hint = (" – Client-Zertifikat im Server als vertrauenswürdig markieren "
                        f"(Datei: {os.path.join(_cert_dir(), 'client_cert.der')})")
            elif "BadUserAccessDenied" in txt or "BadIdentityToken" in txt:
                hint = " – Benutzer/Passwort prüfen"
            raise ConnectionError(f"OPC UA: {type(e).__name__}: {txt}{hint}")
        self.client = c
        self._nodes = {}

    async def _check_cert(self, cert, _app):
        """Zertifikat des Servers prüfen. Ohne Prüfung könnte sich jeder im Netz als Server ausgeben, die Verschlüsselung
        schützte dann auch das Passwort nicht."""
        from cryptography.hazmat.primitives import serialization
        from .. import store
        fp = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()
        want = re.sub(r"[^0-9a-f]", "", str(self.params.get("tls_fingerprint") or "").lower())
        known = want or (store.get_setting(TOFU_KEY, {}) or {}).get(self._cert_key())
        if known and known != fp:
            raise CertChanged(f"Das Zertifikat des Servers ist ein anderes als {'eingetragen' if want else 'beim ersten Verbinden'} "
                              f"(möglicher Angriff oder neues Zertifikat). Erwartet: {known}, jetzt: {fp}. Wenn die Änderung "
                              "gewollt ist, den neuen Fingerprint im Feld „Zertifikat-Fingerprint“ eintragen.")
        self._fp = "" if known else fp

    def _cert_key(self) -> str:
        """Schlüssel des Servers in der Liste der gemerkten Zertifikate."""
        u = urlsplit(self.params["endpoint"].strip())
        return f"{(u.hostname or '').lower()}:{u.port or 4840}"

    def _remember_cert(self):
        """Neues Zertifikat merken, aber erst nach erfolgreicher Anmeldung."""
        if self._fp:
            from .. import store
            store.set_setting(TOFU_KEY, {**(store.get_setting(TOFU_KEY, {}) or {}), self._cert_key(): self._fp})
            self._fp = ""

    def disconnect(self):
        if self.client is not None:
            try:
                self.client.disconnect()
            except Exception:
                pass
            self.client = None

    def _node(self, nid):
        """Node-Objekt zu einer NodeId, wiederverwendet."""
        n = self._nodes.get(nid)
        if n is None:
            from asyncua import ua
            from asyncua.ua import ua_binary
            # Ab asyncua 3.0 nimmt get_node() keinen Text mehr an, deshalb hier selbst umwandeln
            node_id = ua.NodeId.from_string(nid)
            # Nicht übertragbare Werte (z. B. ns über 65535) hier ablehnen, sonst scheitert die Sammelabfrage aller
            ua_binary.nodeid_to_binary(node_id)
            n = self.client.get_node(node_id)
            self._nodes[nid] = n
        return n

    def read(self, variables):
        """Alle Nodes mit einer Anfrage lesen."""
        out, nodes, vids = {}, [], []
        for v in variables:
            nid = (v.get("node_id") or "").strip()
            if not nid:
                out[v["id"]] = ValueError("NodeId fehlt")
                continue
            try:
                nodes.append(self._node(nid))
                vids.append(v["id"])
            except Exception as e:
                out[v["id"]] = ValueError(f"Ungültige NodeId: {e}")
        if not nodes:
            return out
        try:
            dvs = self.client.read_attributes(nodes)  # DataValue mit StatusCode je Knoten
        except Exception:
            self.client.check_connection()  # wirft, wenn Verbindung weg -> Collector verbindet neu
            dvs = None
        if dvs is None:
            for vid, n in zip(vids, nodes):
                try:
                    out[vid] = _plain(n.read_value())
                except Exception as e:
                    out[vid] = e
            return out
        for vid, dv in zip(vids, dvs):
            sc = dv.StatusCode
            if sc is not None and not sc.is_good():
                out[vid] = ValueError(f"Status {sc.name}")
            else:
                out[vid] = _plain(dv.Value.Value if dv.Value is not None else None)
        return out

    def browse(self):
        """Adressraum durchlaufen, begrenzt in Tiefe und Anzahl, weil er sehr groß oder zyklisch sein kann."""
        from asyncua import ua
        start = (self.params.get("browse_start") or "").strip()
        root = self.client.get_node(ua.NodeId.from_string(start)) if start else self.client.get_objects_node()
        items, seen, end = [], set(), time.monotonic() + BROWSE_S

        def full():   # auch Knoten ohne Wert zählen, sonst hält ein Server mit endlosen Ordnern die Suche am Laufen
            return len(items) >= MAX_BROWSE or len(seen) >= MAX_NODES or time.monotonic() > end

        def walk(node, path, depth):
            if depth > 8 or full():
                return
            try:
                refs = node.get_children_descriptions()
            except Exception:
                return
            for r in refs:
                if full():
                    return
                nid = r.NodeId.to_string()
                if nid in seen:
                    continue
                seen.add(nid)
                name = r.BrowseName.Name
                if not start and depth == 0 and name == "Server":
                    continue  # Server-Diagnose überspringen
                p = f"{path}.{name}" if path else name
                if r.NodeClass == ua.NodeClass.Variable:
                    items.append({"name": p, "label": p, "info": nid, "params": {"node_id": nid}})
                if r.NodeClass in (ua.NodeClass.Object, ua.NodeClass.Variable):
                    walk(self.client.get_node(r.NodeId), p, depth + 1)

        walk(root, "", 0)
        return items
