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


_DOLLAR_RE = re.compile(r"\$(?:[^\W\d]\w*)?\$")


def _blank_strings(s: str, dialect: str) -> str | None:
    """Inhalt von '…'-Texten entfernen, alles andere bleibt stehen (auch Kommentare und Bezeichner, darin werden
    verbotene Wörter also weiter gefunden). Ein Hochkomma in einem Kommentar oder Bezeichner beginnt keinen Text.
    None = nicht eindeutig zerlegbar."""
    out, i, n = [], 0, len(s)
    while i < n:
        c, two = s[i], s[i:i + 2]
        if dialect == "mariadb" and re.match(r"/\*M?!", s[i:i + 4]):
            return None                                   # /*! … */ führt der Server aus
        if two == "/*":
            depth, j = 1, i + 2
            while depth and j < n:
                if s[j:j + 2] == "*/":
                    depth, j = depth - 1, j + 2
                elif s[j:j + 2] == "/*" and dialect != "mariadb":   # nur MSSQL und PostgreSQL verschachteln
                    depth, j = depth + 1, j + 2
                else:
                    j += 1
            if depth:
                return None
        elif (two == "--" and (dialect != "mariadb" or i + 2 >= n or s[i + 2] <= " ")) or (c == "#" and dialect == "mariadb"):
            j = s.find("\n", i)
            j = n if j < 0 else j
            if "\r" in s[i:j]:                            # Zeilenende je nach Server verschieden
                return None
        elif c == "$" and dialect == "postgres" and not re.match(r"\w", s[i - 1:i]) and (m := _DOLLAR_RE.match(s, i)):
            j = s.find(m.group(), m.end())
            if j < 0:
                return None
            j += len(m.group())
        elif c in "'\"" or (c == "`" and dialect == "mariadb") or (c == "[" and dialect == "mssql"):
            end = "]" if c == "[" else c
            escapes = c in "'\"" and dialect == "mariadb" or (
                c == "'" and dialect == "postgres" and re.search(r"(?<!\w)[eE]$", s[max(0, i - 2):i]))
            j = i + 1
            while True:
                j = s.find(end, j)
                if j < 0:
                    return None
                body = s[i + 1:j]
                if escapes and (len(body) - len(body.rstrip("\\"))) % 2:
                    return None                           # \' je nach Servereinstellung Ende oder Zeichen
                if s[j + 1:j + 2] != end:
                    break
                j += 2                                    # verdoppelt = Zeichen im Text
            j += 1
            if c == "'":
                out.append("''")
                i = j
                continue
        else:
            j = i + 1
        out.append(s[i:j])
        i = j
    return "".join(out)


def check_readonly(sql: str, dialect: str = "") -> str | None:
    """Fehlertext, wenn die Abfrage nicht wie eine einzelne Leseabfrage aussieht, sonst None.
    dialect = type_id der SQL-Quelle (leer = muss bei allen bestehen). Das ist eine Hilfe gegen Versehen – der echte Schutz ist ein Datenbank-Benutzer nur mit Leserechten."""
    s = sql.strip().rstrip(";").strip()
    if not _START_RE.match(s):
        return "Nur lesende Abfragen (SELECT/WITH) erlaubt"
    if ";" in s:
        return "Nur eine einzelne Abfrage erlaubt (kein ;)"
    for d in (dialect,) if dialect else ("mssql", "mariadb", "postgres"):
        plain = _blank_strings(s, d)   # Inhalt von Texten ignorieren
        if plain is None:
            return "Abfrage nicht eindeutig lesbar (Anführungszeichen, Backslash oder Kommentar prüfen)"
        m = _FORBIDDEN_RE.search(plain)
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
            err = check_readonly(sql, self.type_id)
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
