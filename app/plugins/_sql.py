"""Gemeinsame Basis für SQL-Datenquellen (MSSQL, MariaDB/MySQL, PostgreSQL).

Jede Variable ist eine SQL-Abfrage. Ausgewertet wird die erste Zeile:
- eine Spalte  -> ein Wert (Feld = Variablenname)
- mehrere Spalten -> je Spalte ein Feld (Variablenname.Spalte)
Abfragen laufen in einer Transaktion, die danach zurückgerollt wird.
Empfehlung: einen Datenbank-Benutzer nur mit Leserechten verwenden.
"""
from __future__ import annotations

import datetime as dt
import decimal
import re

from .base import ConnectionPlugin, Field

_START_RE = re.compile(r"^\s*(select|with)\b", re.I)
# Schlüsselwörter, die in einer reinen Leseabfrage nichts verloren haben (auch mitten in der Abfrage)
_FORBIDDEN_RE = re.compile(r"\b(insert|update|delete|drop|alter|create|truncate|merge|grant|revoke|deny|exec|execute|call|"
                           r"into|commit|rollback|savepoint|declare|set|use|backup|restore|shutdown|kill|reconfigure|"
                           r"openrowset|opendatasource|openquery|bulk|load_file|outfile|dumpfile|copy|do|lock|"
                           r"xp_\w+|sp_\w+|pg_read_file|pg_ls_dir|lo_import|lo_export|dblink\w*)\b", re.I)


def check_readonly(sql: str) -> str | None:
    """Fehlertext, wenn die Abfrage nicht wie eine einzelne Leseabfrage aussieht, sonst None.
    Das ist eine Hilfe gegen Versehen – der echte Schutz ist ein Datenbank-Benutzer nur mit Leserechten."""
    s = sql.strip().rstrip(";").strip()
    if not _START_RE.match(s):
        return "Nur lesende Abfragen (SELECT/WITH) erlaubt"
    if ";" in s:
        return "Nur eine einzelne Abfrage erlaubt (kein ;)"
    m = _FORBIDDEN_RE.search(re.sub(r"'(?:[^']|'')*'", "''", s))   # Inhalt von Texten ignorieren
    if m:
        return f"„{m.group(1)}“ ist in einer Leseabfrage nicht erlaubt"
    return None


def _norm_value(v):
    """Datentypen der Datenbank in Zahl oder Text wandeln."""
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v).hex()
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, dt.timedelta):
        return v.total_seconds()
    return v


def sql_fields(default_port: int, extra: list[Field] | None = None) -> list[Field]:
    """Gemeinsame Verbindungsfelder der SQL-Quellen."""
    return [
        Field("host", "Server", required=True),
        Field("port", "Port", "number", default_port),
        Field("database", "Datenbank", required=True),
        Field("user", "Benutzer", required=True),
        Field("password", "Passwort", "password"),
        *(extra or []),
        Field("timeout", "Timeout (s)", "number", 10),
    ]


SQL_VARIABLE_FIELDS = [
    Field("query", "SQL-Abfrage", "textarea", required=True,
          help="Nur lesen (SELECT, eine Abfrage). Datenbank-Benutzer nur mit Leserechten verwenden (z. B. db_datareader)! Erste Zeile wird ausgewertet; mehrere Spalten = mehrere Felder. "
               "Beispiel: SELECT TOP 1 leistung, temperatur FROM messwerte ORDER BY zeit DESC"),
]


class SqlPlugin(ConnectionPlugin):
    """SQL-Datenbank als Quelle: je Variable eine lesende Abfrage, die erste Spalte der ersten Zeile ist der
    Wert."""

    variable_fields = SQL_VARIABLE_FIELDS
    supports_browse = True
    #: Abfrage, die (schema, tabelle, spalte, typ) liefert – für "Variablen suchen"
    browse_sql = ""

    def __init__(self, params):
        super().__init__(params)
        self.conn = None

    def _open(self):
        raise NotImplementedError

    def connect(self):
        self.conn = self._open()

    def disconnect(self):
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None

    def _run(self, sql):
        """Abfrage ausführen, danach immer Rollback: Es soll nie eine Transaktion offen bleiben oder etwas
        geändert werden."""
        cur = self.conn.cursor()
        try:
            cur.execute(sql)
            row = cur.fetchone() if cur.description else None
            cols = [d[0] for d in cur.description] if cur.description else []
            return cols, row
        finally:
            try:
                cur.close()
            finally:
                self.conn.rollback()

    def read(self, variables):
        out = {}
        for v in variables:
            sql = (v.get("query") or "").strip().rstrip(";")
            if not sql:
                out[v["id"]] = ValueError("SQL-Abfrage fehlt")
                continue
            err = check_readonly(sql)
            if err:
                out[v["id"]] = ValueError(err)
                continue
            try:
                cols, row = self._run(sql)
            except Exception as e:
                if self._is_disconnect(e):
                    raise
                out[v["id"]] = e
                continue
            if row is None:
                continue  # keine Zeile -> nichts schreiben
            if len(row) == 1:
                out[v["id"]] = _norm_value(row[0])
            else:
                out[v["id"]] = {str(c or f"spalte{i + 1}"): _norm_value(x) for i, (c, x) in enumerate(zip(cols, row))
                                if x is not None}
        return out

    def _is_disconnect(self, e) -> bool:
        """Ist die Verbindung weg? Dann neu verbinden, statt den Fehler jeder Variable einzeln zuzuordnen."""
        txt = f"{type(e).__name__} {e}".lower()
        return any(k in txt for k in ("operationalerror", "interfaceerror", "connection", "server has gone away",
                                      "lost connection", "closed"))

    def browse(self):
        """Alle Spalten auflisten, mit einer einfachen Abfrage als Vorschlag."""
        cur = self.conn.cursor()
        try:
            cur.execute(self.browse_sql)
            rows = cur.fetchall()
        finally:
            cur.close()
            self.conn.rollback()
        items = []
        for schema, table, col, typ in rows[:5000]:
            items.append({
                "name": f"{table}.{col}",
                "label": f"{schema}.{table}.{col}",
                "info": str(typ),
                "params": {"query": self.latest_sql(schema, table, col)},
            })
        return items

    def latest_sql(self, schema, table, col) -> str:
        """Vorschlag für die Abfrage beim Übernehmen aus der Suche (ohne Sortierung, bitte anpassen)."""
        return f"SELECT {self.q(col)} FROM {self.q(schema)}.{self.q(table)} LIMIT 1"

    @staticmethod
    def q(name):
        return '"' + str(name).replace('"', '""') + '"'
