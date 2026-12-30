"""PostgreSQL: Klartext-Passwort nur mit geprüftem Zertifikat. Startet einen eigenen Server, falls installiert."""
import glob
import os
import shutil
import socket
import subprocess

import psycopg
import pytest

from app.plugins.sql_sources import PostgresPlugin
from app.targets import PG_CLEARTEXT, PostgresTarget

BIN = (sorted(glob.glob("/usr/lib/postgresql/*/bin")) or [""])[-1]
AS_PG = ["runuser", "-u", "postgres", "--"] if hasattr(os, "geteuid") and os.geteuid() == 0 else []


@pytest.fixture(scope="module")
def pg():
    """Server mit drei Benutzern, je einer Anmeldeart, und selbstsigniertem Zertifikat."""
    if not BIN or not shutil.which("openssl") or (AS_PG and not shutil.which("runuser")):
        pytest.skip("PostgreSQL-Server oder openssl nicht installiert")
    import tempfile
    d = tempfile.mkdtemp(prefix="dcpg")
    os.chmod(d, 0o777)
    data = f"{d}/data"

    def run(*a):
        subprocess.run([*AS_PG, *a], check=True, capture_output=True, cwd=d, timeout=60)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    run(f"{BIN}/initdb", "-D", data, "-A", "trust", "-U", "postgres")
    run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost", "-days", "2",
        "-addext", "subjectAltName=DNS:localhost", "-keyout", f"{data}/server.key", "-out", f"{data}/server.crt")
    run("sh", "-c", f"chmod 600 {data}/server.key; cp {data}/server.crt {d}/ca.pem; chmod 644 {d}/ca.pem; printf '%s\\n' "
        "'host all postgres all trust' 'host all klar all password' 'host all md all md5' 'host all scram all scram-sha-256' "
        f"> {data}/pg_hba.conf")
    run(f"{BIN}/pg_ctl", "-D", data, "-w", "-l", f"{d}/log", "-o",
        f"-p {port} -c listen_addresses=localhost -c ssl=on -k {d}", "start")
    try:
        with psycopg.connect(host="localhost", port=port, user="postgres", dbname="postgres", autocommit=True) as c:
            c.execute("CREATE USER klar PASSWORD 'pw'")
            c.execute("CREATE USER scram PASSWORD 'pw'")
            c.execute("SET password_encryption='md5'")
            c.execute("CREATE USER md PASSWORD 'pw'")
        yield {"host": "localhost", "port": port, "database": "postgres", "password": "pw"}, f"{d}/ca.pem"
    finally:
        run(f"{BIN}/pg_ctl", "-D", data, "-m", "immediate", "stop")
        shutil.rmtree(d, ignore_errors=True)


@pytest.mark.parametrize("cls", [PostgresTarget, PostgresPlugin])
def test_klartext_nur_mit_geprueftem_zertifikat(pg, cls, monkeypatch):
    par, ca = pg
    monkeypatch.setattr("app.targets.safe_path", lambda p: p)
    for mode in ("", "disable", "prefer", "require"):
        for user in ("scram", "md", "postgres"):            # bestehende Installationen laufen weiter
            cls({**par, "user": user, "sslmode": mode})._open().close()
        with pytest.raises(psycopg.OperationalError) as e:
            cls({**par, "user": "klar", "sslmode": mode})._open()
        assert str(e.value) == PG_CLEARTEXT
    for mode in ("verify-ca", "verify-full"):
        cls({**par, "user": "klar", "sslmode": mode, "ssl_ca": ca})._open().close()
    with pytest.raises(psycopg.OperationalError) as e:      # falsches Passwort: normale Meldung
        cls({**par, "user": "scram", "password": "x"})._open()
    assert PG_CLEARTEXT not in str(e.value)


def test_frist_bei_stummem_server(pg):
    """Antwortet der Server nicht mehr, trennt pg_limit die Verbindung (statement_timeout käme nie)."""
    import signal
    import time

    from app.targets import pg_limit
    par, _ = pg
    t = PostgresTarget({**par, "user": "postgres"})
    c = t._conn()
    pid = c.info.backend_pid
    with pg_limit(lambda: t.conn, 0.2):   # rechtzeitig fertig: Verbindung bleibt
        assert c.execute("SELECT 1").fetchone() == (1,)
    time.sleep(0.4)
    c.execute("SELECT 1")
    os.kill(pid, signal.SIGSTOP)
    try:
        t0 = time.monotonic()
        with pytest.raises(psycopg.OperationalError), pg_limit(lambda: t.conn, 0.5):
            c.execute("SELECT 1")
        assert time.monotonic() - t0 < 5
    finally:
        os.kill(pid, signal.SIGCONT)
        t.close()
