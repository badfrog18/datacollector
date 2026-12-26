"""Startet den Webserver (Docker, Raspberry Pi), wahlweise mit HTTPS.

Umgebungsvariablen:
  PORT=8080            Port
  HTTPS=1              HTTPS einschalten (Standard aus). Ohne eigenes Zertifikat wird ein
                       selbstsigniertes in <Datenordner>/tls/ erzeugt.
  TLS_CERT, TLS_KEY    eigenes Zertifikat/Schlüssel (PEM)
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import logging
import os
import socket

log = logging.getLogger("datacollector.run")
# Ruhende Browser-Verbindungen so lange offen halten. Die Vorgabe von uvicorn (5 s) ist genau der Takt der
# Dashboards: Jede Abfrage traf dann auf eine gerade geschlossene Verbindung, mit HTTPS samt neuem Handshake.
KEEP_ALIVE_S = 75


def data_dir() -> str:
    """Datenordner, dort liegt collector.db."""
    return os.path.dirname(os.path.abspath(os.environ.get("COLLECTOR_DB", "/data/collector.db")))


def self_signed(cert_path: str, key_path: str, names: list[str] | None = None):
    """Selbstsigniertes Zertifikat (10 Jahre) für Hostname/IPs erzeugen, falls nicht vorhanden."""
    if os.path.exists(cert_path) and os.path.exists(key_path):
        return cert_path, key_path
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    os.makedirs(os.path.dirname(cert_path), exist_ok=True)
    host = socket.gethostname()
    names = names or [host, "localhost"]
    san = []
    for n in dict.fromkeys(names + ["127.0.0.1"]):
        try:
            san.append(x509.IPAddress(ipaddress.ip_address(n)))
        except ValueError:
            san.append(x509.DNSName(n))
    key = ec.generate_private_key(ec.SECP256R1())
    subj = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Datencollector {host}")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subj).issuer_name(subj).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName(san), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    with open(cert_path, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    fp = cert.fingerprint(hashes.SHA256()).hex(":").upper()
    log.warning("Selbstsigniertes HTTPS-Zertifikat erzeugt: %s (SHA-256 %s)", cert_path, fp)
    return cert_path, key_path


def tls_files() -> tuple[str, str] | None:
    """Zertifikat und Schlüssel: eigene aus TLS_CERT/TLS_KEY, mit HTTPS=1 selbst signiert, sonst None (HTTP)."""
    if os.environ.get("TLS_CERT") and os.environ.get("TLS_KEY"):
        return os.environ["TLS_CERT"], os.environ["TLS_KEY"]
    if os.environ.get("HTTPS", "").strip().lower() in ("1", "true", "ja", "yes", "on"):
        d = os.path.join(data_dir(), "tls")
        return self_signed(os.path.join(d, "cert.pem"), os.path.join(d, "key.pem"))
    return None


def main():
    """Webserver starten. X-Forwarded-Header zählen nur von FORWARDED_ALLOW_IPS, sonst könnte jeder Client
    seine IP fälschen und die Sperre bei Fehlversuchen umgehen."""
    import uvicorn
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    port = int(os.environ.get("PORT", "8080"))
    kw = {}
    tls = tls_files()
    if tls:
        kw = {"ssl_certfile": tls[0], "ssl_keyfile": tls[1]}
    log.info("Webserver auf Port %s (%s)", port, "HTTPS" if tls else "HTTP")
    uvicorn.run("app.main:app", host=os.environ.get("HOST", "0.0.0.0"), port=port, access_log=False, timeout_keep_alive=KEEP_ALIVE_S,
                proxy_headers=True, forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1"), **kw)


if __name__ == "__main__":
    main()
