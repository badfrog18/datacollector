"""SQL-Datenquellen: Microsoft SQL Server, MariaDB/MySQL, PostgreSQL."""
from __future__ import annotations

from .base import Field, timeout_s
from ._sql import SqlPlugin, sql_fields

MAX_QUERY_S = 300   # Abfragen dürfen länger dauern als Geräte antworten
NUMERIC_HINT = "nur Spalten mit Zahlen-/Bool-Typ"


def _timeout(p: dict) -> int:
    """Zeitgrenze in ganzen Sekunden; 0 hieße bei den Treibern „unbegrenzt“."""
    return max(1, int(timeout_s(p, 10, MAX_QUERY_S)))


class MssqlPlugin(SqlPlugin):
    """Microsoft SQL Server als Quelle."""

    type_id = "mssql"
    label = "Microsoft SQL Server"
    description = "Liest Werte per SQL-Abfrage aus MSSQL (Treiber: pymssql/FreeTDS)."
    connection_fields = [Field(f.key, f.label, f.type, f.default, False if f.key == "user" else f.required, f.options, f.help)
                         for f in sql_fields(1433, [
        Field("instance", "Instanzname", help="Nur bei benannter Instanz ohne festen Port, z. B. SQLEXPRESS"),
        Field("auth", "Anmeldung", "select", "SQL-Server-Login",
              options=["SQL-Server-Login", "Windows (Konto des Programms/Dienstes)", "Windows-Benutzer (DOMÄNE\\Benutzer)"],
              help="Windows: nur wenn der Collector unter Windows läuft. 'Konto des Dienstes' = integrierte Anmeldung ohne Passwort."),
    ])]
    browse_sql = """
        SELECT TOP 5000 TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS
        WHERE DATA_TYPE IN ('int','bigint','smallint','tinyint','bit','decimal','numeric','float','real','money','smallmoney')
        ORDER BY TABLE_SCHEMA, TABLE_NAME, ORDINAL_POSITION"""

    def _open(self):
        import pymssql
        p = self.params
        server = p["host"] + (f"\\{p['instance']}" if p.get("instance") else "")
        from ..targets import mssql_credentials
        t = _timeout(p)
        kwargs = dict(server=server, database=p["database"], login_timeout=min(t, 60), timeout=t, autocommit=False, **mssql_credentials(p))
        if not p.get("instance"):
            kwargs["port"] = str(int(p.get("port") or 1433))
        return pymssql.connect(**kwargs)

    def latest_sql(self, schema, table, col):
        return f"SELECT TOP 1 {self.q(col)} FROM {self.q(schema)}.{self.q(table)}"

    @staticmethod
    def q(name):
        return "[" + str(name).replace("]", "]]") + "]"


class MariaDbPlugin(SqlPlugin):
    """MariaDB/MySQL als Quelle, die Sitzung ist nur lesend."""

    type_id = "mariadb"
    label = "MariaDB / MySQL"
    description = "Liest Werte per SQL-Abfrage aus MariaDB oder MySQL (Treiber: PyMySQL)."
    connection_fields = sql_fields(3306)
    browse_sql = """
        SELECT TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND DATA_TYPE IN ('int','bigint','smallint','tinyint','mediumint','bit','decimal','float','double')
        ORDER BY TABLE_NAME, ORDINAL_POSITION LIMIT 5000"""

    def _open(self):
        import pymysql
        p = self.params
        t = _timeout(p)
        return pymysql.connect(host=p["host"], port=int(p.get("port") or 3306), user=p["user"],
                               password=p.get("password") or "", database=p["database"], connect_timeout=min(t, 60),
                               read_timeout=t, autocommit=False, charset="utf8mb4",
                               init_command="SET SESSION TRANSACTION READ ONLY")

    def latest_sql(self, schema, table, col):
        return f"SELECT {self.q(col)} FROM {self.q(schema)}.{self.q(table)} LIMIT 1"

    @staticmethod
    def q(name):
        return "`" + str(name).replace("`", "``") + "`"

    def _run(self, sql):
        """ping() vorher erkennt eine vom Server geschlossene Verbindung, dann verbindet der Worker neu."""
        self.conn.ping(reconnect=False)
        return super()._run(sql)


class PostgresPlugin(SqlPlugin):
    """PostgreSQL als Quelle; Zeitgrenze und Nur-Lesen setzt schon der Verbindungsaufbau."""

    type_id = "postgres"
    label = "PostgreSQL"
    description = "Liest Werte per SQL-Abfrage aus PostgreSQL (Treiber: psycopg 3)."
    connection_fields = sql_fields(5432, [
        Field("sslmode", "SSL", "select", "prefer", options=["disable", "prefer", "require", "verify-ca", "verify-full"],
              help="verify-full = Zertifikat und Servername prüfen (empfohlen, ggf. CA-Datei angeben)"),
        Field("ssl_ca", "CA-Zertifikat (Datei)", help="Pfad zur PEM-Datei, nur bei verify-ca/verify-full nötig, wenn nicht öffentlich signiert"),
    ])
    browse_sql = """
        SELECT table_schema, table_name, column_name, data_type FROM information_schema.columns
        WHERE table_schema NOT IN ('pg_catalog','information_schema')
          AND data_type IN ('integer','bigint','smallint','numeric','real','double precision','boolean')
        ORDER BY table_schema, table_name, ordinal_position LIMIT 5000"""

    def _open(self):
        from ..targets import pg_connect
        t = _timeout(self.params)
        return pg_connect(self.params, min(t, 60),
                          options=f"-c statement_timeout={t * 1000} -c default_transaction_read_only=on")

    def _run(self, sql):
        """statement_timeout setzt nur der Server durch, deshalb zusätzlich eine eigene Frist."""
        from ..targets import pg_limit
        with pg_limit(lambda: self.conn, _timeout(self.params) + 10):
            return super()._run(sql)

    def browse(self):
        from ..targets import pg_limit
        with pg_limit(lambda: self.conn, _timeout(self.params) + 10):
            return super().browse()
