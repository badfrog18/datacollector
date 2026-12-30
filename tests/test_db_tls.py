"""Verschlüsselung zu SQL Server und MariaDB/MySQL.

Ohne Server nur die Einstellungen. Echte Server über DC_TEST_TLS (JSON):
{"ca": "…/ca.pem", "falsche_ca": "…", "mssql": {…}, "mariadb": {…}, "mariadb_ohne_tls": {…}} mit Zertifikat für den Hostnamen."""
import json
import os
import ssl

import pymssql
import pymysql
import pytest

from app import targets
from app.plugins.sql_sources import MariaDbPlugin, MssqlPlugin
from app.targets import MariaDbTarget, MssqlTarget

ENV = json.loads(os.environ.get("DC_TEST_TLS") or "{}")
BASE = {"host": "db", "database": "d", "user": "u", "password": "p"}


@pytest.fixture()
def calls(monkeypatch, tmp_path):
    out = []
    monkeypatch.setattr(pymssql, "connect", lambda **kw: out.append(kw))
    monkeypatch.setattr(pymysql, "connect", lambda **kw: out.append(kw))
    monkeypatch.setattr(pymysql.connections.Connection, "__init__", lambda self, **kw: out.append(kw))
    monkeypatch.setattr(pymysql.connections.Connection, "__del__", lambda self: None)
    monkeypatch.setattr(targets, "safe_path", lambda p: p)
    monkeypatch.setattr(targets, "_FREETDS", {"lock": targets._FREETDS["lock"], "sections": {}, "file": None})
    monkeypatch.setenv("FREETDSCONF", "")
    return out


@pytest.mark.parametrize("cls", [MssqlTarget, MssqlPlugin])
def test_mssql_einstellungen(calls, cls, tmp_path, monkeypatch):
    own = tmp_path / "eigene.conf"
    own.write_text("[global]\n\ttext size = 1")
    monkeypatch.setenv("FREETDSCONF", str(own))
    for p in ({}, {"sslmode": ""}, {"sslmode": "prefer"}):              # Bestehendes bleibt, wie es war
        cls({**BASE, **p})._open()
        kw = calls.pop()
        assert kw["server"] == "db" and kw["port"] == "1433" and "encryption" not in kw
    cls({**BASE, "sslmode": "require"})._open()
    assert calls.pop()["encryption"] == "require"
    cls({**BASE, "sslmode": "verify-full", "ssl_ca": "/x/ca.pem", "instance": "SQLEXPRESS"})._open()
    kw = calls.pop()
    with open(os.environ["FREETDSCONF"], encoding="utf-8") as f:
        conf = f.read()
    assert kw["encryption"] == "require" and f"[{kw['server']}]" in conf and conf.startswith("[global]")
    for line in ("host = db", "instance = SQLEXPRESS", "ca file = /x/ca.pem", "check certificate hostname = yes"):
        assert line in conf
    with pytest.raises(ValueError):
        cls({**BASE, "host": "db\nca file = /tmp/x", "sslmode": "verify-full"})._open()
    with pytest.raises(ValueError):
        cls({**BASE, "sslmode": "verify"})._open()                      # Tippfehler darf nicht ungeprüft verbinden


@pytest.mark.parametrize("cls", [MariaDbTarget, MariaDbPlugin])
def test_mysql_einstellungen(calls, cls):
    cls(dict(BASE))._open()
    kw = calls.pop()
    assert "ssl" not in kw
    for plugin in (b"mysql_clear_password", b"dialog", b"sha256_password"):
        with pytest.raises(pymysql.err.OperationalError, match="Klartext"):
            kw["auth_plugin_map"][plugin](None).authenticate(None)
    cls({**BASE, "sslmode": "require"})._open()
    assert calls.pop()["ssl"].verify_mode == ssl.CERT_NONE
    cls({**BASE, "sslmode": "verify-full"})._open()
    kw = calls.pop()
    assert kw["ssl"].check_hostname and kw["ssl"].verify_mode == ssl.CERT_REQUIRED and "auth_plugin_map" not in kw


@pytest.mark.parametrize("name", ["sha256_password", "mysql_clear_password", "dialog"])
def test_mysql_anmeldeart_aus_der_begruessung(monkeypatch, name):
    """PyMySQL schickt das Passwort bei sha256_password schon mit der ersten Antwort, ohne auth_plugin_map zu fragen."""
    def begruessung(self, sock=None):
        self._auth_plugin_name = name
        self._request_authentication()
    monkeypatch.setattr(pymysql.connections.Connection, "connect", begruessung)
    with pytest.raises(pymysql.err.OperationalError, match="Klartext"):
        targets.mysql_connect(dict(BASE))


def _verschluesselt(cls, p):
    c = cls(p)._open()
    try:
        cur = c.cursor()
        if "Mssql" in cls.__name__:
            cur.execute("SELECT encrypt_option FROM sys.dm_exec_connections WHERE session_id = @@SPID")
            return cur.fetchone()[0] == "TRUE"
        cur.execute("SHOW STATUS LIKE 'Ssl_cipher'")
        return bool(cur.fetchone()[1])
    finally:
        c.close()


@pytest.mark.skipif(not ENV, reason="kein Server (DC_TEST_TLS)")
@pytest.mark.parametrize("cls,key", [(MssqlTarget, "mssql"), (MssqlPlugin, "mssql"),
                                     (MariaDbTarget, "mariadb"), (MariaDbPlugin, "mariadb")])
def test_echte_server(cls, key, monkeypatch):
    monkeypatch.setattr(targets, "safe_path", lambda p: p)
    p = ENV[key]
    _verschluesselt(cls, p)                                             # ohne Einstellung weiter möglich
    assert _verschluesselt(cls, {**p, "sslmode": "require"})
    assert _verschluesselt(cls, {**p, "sslmode": "verify-full", "ssl_ca": ENV["ca"]})
    for falsch in ({"ssl_ca": ENV["falsche_ca"]}, {}, {"ssl_ca": ENV["ca"], "host": "127.0.0.1"}):
        with pytest.raises((pymssql.OperationalError, pymysql.err.OperationalError)):
            _verschluesselt(cls, {**p, "sslmode": "verify-full", **falsch})
    if key == "mariadb":
        with pytest.raises(pymysql.err.OperationalError):
            _verschluesselt(cls, {**ENV["mariadb_ohne_tls"], "sslmode": "require"})
        assert not _verschluesselt(cls, ENV["mariadb_ohne_tls"])
