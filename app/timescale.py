"""TimescaleDB (Erweiterung für PostgreSQL) als Schreibziel.

Gleiche Tabellen wie bei PostgreSQL, aber als Hypertable: TimescaleDB teilt sie nach Zeit in Abschnitte (Chunks) und
komprimiert ältere Abschnitte im Hintergrund. Verlauf, Verbrauch, Berichte und Grafana lesen sie mit demselben SQL.

Unterschiede zu PostgresTarget:
* Keine Spalte id: Ein Primärschlüssel müsste bei einer Hypertable die Zeit enthalten, der Collector braucht keinen.
* Löschen nach Alter entfernt ganze Abschnitte (drop_chunks), statt Zeilen einzeln aus komprimierten zu holen.
* Die Einstellungen (Abschnittslänge, Komprimierung) werden bei jedem Verbindungsaufbau mit der Datenbank abgeglichen.

Verwendet werden die Funktionen mit den alten Namen (add_compression_policy statt add_columnstore_policy): Sie gehen
mit allen Versionen 2.x. Komprimieren kann nur die Community-Ausgabe, die reine Apache-Ausgabe (Image-Tag „-oss“,
manche Cloud-Anbieter) legt nur Hypertables an.
"""
from __future__ import annotations

import logging

from . import targets as _targets
from .plugins.base import Field
from .retention import FIELDS as _RET_FIELDS, SqlBackend
from .targets import PostgresTarget

log = logging.getLogger(__name__)

TYPE_ID = "timescaledb"
MIN_VERSION = (2, 14)   # ab hier ist die Zeilengrenze für Änderungen in komprimierten Abschnitten einstellbar
CHUNK_DAYS = 7
COMPRESS_DAYS = 7
NOT_PRELOADED = ("TimescaleDB ist installiert, wird vom Server aber nicht geladen. Das passiert, wenn der Datenordner mit "
                 "einem PostgreSQL-Image ohne TimescaleDB angelegt wurde. Als Administrator in der Datenbank ausführen: "
                 "ALTER SYSTEM SET shared_preload_libraries = 'timescaledb'; danach den Datenbank-Container neu starten. "
                 "Stehen in dieser Einstellung schon andere Bibliotheken, diese mit angeben.")


def _days(params: dict, key: str, default: int, low: int, high: int, label: str) -> int:
    """Ganze Tage aus den Einstellungen, leer ergibt die Vorgabe."""
    v = params.get(key)
    if v is None or v == "":
        return default
    try:
        f = float(v)
    except (TypeError, ValueError):
        f = -1.0
    if not low <= f <= high or f != int(f):   # NaN fällt schon beim Vergleich durch
        raise ValueError(f"„{label}“: nur ganze Zahlen von {low} bis {high}")
    return int(f)


class TimescaleTarget(PostgresTarget):
    type_id = TYPE_ID
    label = "TimescaleDB (PostgreSQL)"
    description = ("PostgreSQL mit der Erweiterung TimescaleDB: Tabellen werden nach Zeit geteilt und ältere Werte "
                   "automatisch komprimiert (deutlich weniger Speicher). Für PostgreSQL ohne die Erweiterung den Typ "
                   "„PostgreSQL“ wählen.")
    default_port = 5432
    fields_extra = [
        *PostgresTarget.fields_extra,
        Field("compress_days", "Komprimieren nach (Tage, 0 = aus)", "number", COMPRESS_DAYS,
              help="Komprimierte Werte bleiben normal lesbar. Komprimiert wird ein Abschnitt erst, wenn alle seine "
                   "Werte so alt sind."),
        Field("chunk_days", "Abschnittslänge (Tage)", "number", CHUNK_DAYS,
              help="Gilt für neue Abschnitte. 7 passt für die meisten Anlagen, bei mehreren Tausend Variablen im "
                   "Sekundentakt besser 1."),
    ]

    def __init__(self, params):
        super().__init__(params)
        self._version = ""
        self._schema = "public"     # Schema der Erweiterung, meist public
        self._can_compress = True   # False bei der Apache-Ausgabe

    @staticmethod
    def validate(params: dict):
        """Eigene Felder prüfen (Aufruf beim Speichern, siehe app/web/databases.py)."""
        _days(params, "compress_days", COMPRESS_DAYS, 0, 36500, "Komprimieren nach")
        _days(params, "chunk_days", CHUNK_DAYS, 1, 365, "Abschnittslänge")

    def _fn(self, name: str) -> str:
        """Funktion der Erweiterung mit Schema, weil das nicht im Suchpfad stehen muss."""
        return '"' + self._schema.replace('"', '""') + '".' + name

    # --- Verbindung ---
    def _open(self):
        conn = super()._open()
        try:
            conn.autocommit = True
            self._check_extension(conn)
            # Die Verdichtung (app/retention.py) ersetzt Werte auch in komprimierten Abschnitten. Ab Werk bricht
            # TimescaleDB das nach 100.000 entpackten Zeilen ab.
            conn.execute("SET timescaledb.max_tuples_decompressed_per_dml_transaction = 0")
            conn.autocommit = False
        except Exception:
            conn.close()
            raise
        return conn

    def _check_extension(self, conn):
        """Erweiterung prüfen und in einer neuen Datenbank einschalten; Version und Ausgabe merken."""
        q = ("SELECT e.extversion, n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace "
             "WHERE e.extname = 'timescaledb'")
        row = conn.execute(q).fetchone()
        if row is None:
            if conn.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'timescaledb'").fetchone() is None:
                raise ValueError("Auf diesem Server ist TimescaleDB nicht installiert. Den Typ „PostgreSQL“ wählen oder "
                                 "ein Image mit TimescaleDB verwenden.")
            try:
                conn.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")
            except Exception as e:
                if "must be preloaded" in str(e):   # z. B. Datenordner, den ein Image ohne TimescaleDB angelegt hat
                    raise ValueError(NOT_PRELOADED) from e
                why = str(e).splitlines()[0] if str(e) else type(e).__name__
                raise ValueError(f"TimescaleDB lässt sich in dieser Datenbank nicht einschalten: {why}") from e
            row = conn.execute(q).fetchone()
        self._version, self._schema = row
        if tuple(int(x) for x in self._version.split("-")[0].split(".")[:2]) < MIN_VERSION:
            raise ValueError(f"TimescaleDB {self._version} ist zu alt, nötig ist mindestens "
                             f"{'.'.join(map(str, MIN_VERSION))}")
        lic = conn.execute("SELECT current_setting('timescaledb.license', true)").fetchone()[0]
        self._can_compress = lic != "apache"

    # --- Tabellen ---
    def _create_sql(self, t):
        return self._without_id(super()._create_sql(t))

    def _create_wide_sql(self, t):
        return self._without_id(super()._create_wide_sql(t))

    @staticmethod
    def _without_id(sqls: list[str]) -> list[str]:
        """Anlegen wie bei PostgreSQL, nur ohne die Spalte id."""
        return [s.replace("id BIGSERIAL PRIMARY KEY,", "") for s in sqls]

    def _after_create(self, cur, t):
        """Tabelle zur Hypertable machen und Einstellungen abgleichen (gleiche Transaktion wie CREATE TABLE)."""
        t = t.lower()
        chunk = _days(self.params, "chunk_days", CHUNK_DAYS, 1, 365, "Abschnittslänge")
        known = "SELECT compression_enabled FROM timescaledb_information.hypertables " \
                "WHERE hypertable_schema = current_schema() AND hypertable_name = %s"
        cur.execute(known, (t,))
        row = cur.fetchone()
        if row is None:
            cur.execute(f"SELECT 1 FROM {self.q(t)} LIMIT 1")
            if cur.fetchone():   # nicht ungefragt umbauen: sperrt die Tabelle und dauert je nach Größe lange
                raise ValueError(f"Die Tabelle {t} enthält schon Werte und ist keine Hypertable. Einen anderen "
                                 f"Tabellennamen wählen oder die Tabelle von Hand umstellen.")
            # leere Tabelle vom Typ „PostgreSQL“: Der Primärschlüssel auf id verhindert die Hypertable
            cur.execute(f"ALTER TABLE {self.q(t)} DROP COLUMN IF EXISTS id")
            cur.execute(f"SELECT {self._fn('create_hypertable')}(%s::regclass, 'zeit'::name, "
                        f"chunk_time_interval => make_interval(days => %s), create_default_indexes => false)",
                        (self.q(t), chunk))
            log.info("TimescaleDB: Hypertable %s angelegt, Abschnitte zu %d Tagen", t, chunk)
            row = (False,)
        # Fehlt das Recht (z. B. gehört die Tabelle einem anderen Benutzer), trotzdem weiter schreiben
        try:
            with cur.connection.transaction():
                self._apply_settings(cur, t, chunk, bool(row[0]))
        except Exception as e:
            if (t, "settings") not in self._warned:
                self._warned.add((t, "settings"))
                log.warning("TimescaleDB: Einstellungen der Tabelle %s konnten nicht geändert werden: %s", t,
                            str(e).splitlines()[0][:200] if str(e) else type(e).__name__)

    def _apply_settings(self, cur, t: str, chunk: int, enabled: bool):
        """Abschnittslänge und Komprimierung einstellen, nur wo sie abweichen."""
        cur.execute("SELECT time_interval = make_interval(days => %s) FROM timescaledb_information.dimensions "
                    "WHERE hypertable_schema = current_schema() AND hypertable_name = %s AND column_name = 'zeit'",
                    (chunk, t))
        r = cur.fetchone()
        if r and not r[0]:
            cur.execute(f"SELECT {self._fn('set_chunk_time_interval')}(%s::regclass, make_interval(days => %s))",
                        (self.q(t), chunk))
        if not self._can_compress:
            return
        days = _days(self.params, "compress_days", COMPRESS_DAYS, 0, 36500, "Komprimieren nach")
        cur.execute("SELECT (config->>'compress_after')::interval = make_interval(days => %s) "
                    "FROM timescaledb_information.jobs WHERE hypertable_schema = current_schema() "
                    "AND hypertable_name = %s AND config ? 'compress_after'", (days, t))
        r = cur.fetchone()
        if r and (not days or not r[0]):
            cur.execute(f"SELECT {self._fn('remove_compression_policy')}(%s::regclass)", (self.q(t),))
            r = None
        if days and not r:
            if not enabled:   # eine von Hand gewählte Sortierung bleibt unverändert
                seg = "verbindung" if self.wide else "measurement, verbindung, feld"
                cur.execute(f"ALTER TABLE {self.q(t)} SET (timescaledb.compress, "
                            f"timescaledb.compress_segmentby = '{seg}', timescaledb.compress_orderby = 'zeit')")
            cur.execute(f"SELECT {self._fn('add_compression_policy')}(%s::regclass, make_interval(days => %s))",
                        (self.q(t), days))
            log.info("TimescaleDB: %s wird nach %d Tagen komprimiert", t, days)

    def _insert(self, cur, t, names, rows):
        """Per COPY statt INSERT: Bei einer Hypertable kostet jedes einzelne INSERT zusätzlich die Suche nach dem
        passenden Abschnitt."""
        with cur.copy(f"COPY {self.q(t)} ({','.join(self.q(n) for n in names)}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row(row)

    def after_import(self, tables: list[str], until: float):
        """Nach einem Abschnitt der Übernahme alter Werte (app/migrate.py): fertige Abschnitte gleich komprimieren.
        Sonst lägen bis zum nächsten Lauf des Hintergrundauftrags alle Werte unkomprimiert auf der Platte."""
        days = _days(self.params, "compress_days", COMPRESS_DAYS, 0, 36500, "Komprimieren nach")
        if not days or not self._can_compress:
            return
        conn = self._conn()
        for t in tables:
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT format('%%I.%%I', c.chunk_schema, c.chunk_name) FROM timescaledb_information.chunks c "
                                "JOIN timescaledb_information.hypertables h USING (hypertable_schema, hypertable_name) "
                                "WHERE c.hypertable_schema = current_schema() AND c.hypertable_name = %s AND h.compression_enabled "
                                "AND NOT c.is_compressed AND c.range_end <= to_timestamp(%s) "
                                "AND c.range_end <= now() - make_interval(days => %s) ORDER BY c.range_end",
                                (t.lower(), until, days))
                    for (chunk,) in cur.fetchall():
                        cur.execute(f"SELECT {self._fn('compress_chunk')}(%s::regclass, if_not_compressed => true)", (chunk,))
                        conn.commit()   # je Abschnitt, damit Sperren kurz bleiben
                conn.commit()
            except Exception as e:  # nur Platz: Der Hintergrundauftrag holt es nach
                conn.rollback()
                log.warning("TimescaleDB: Komprimieren von %s nach der Übernahme: %s", t,
                            str(e).splitlines()[0][:200] if str(e) else type(e).__name__)

    # --- Test und Aufbewahrung ---
    def test(self):
        self.validate(self.params)
        info = super().test()["info"]
        out = [info, f"TimescaleDB {self._version}"]
        if not self._can_compress:
            out.append("Diese Ausgabe von TimescaleDB (Apache-Lizenz) kann nicht komprimieren.")
        return {"info": "\n".join(out)}

    def retention_backend(self, tid):
        """Verdichtung wie bei den anderen SQL-Datenbanken, Löschen über ganze Abschnitte."""
        return TimescaleBackend(self, tid)


class TimescaleBackend(SqlBackend):
    def purge(self, unit, before):
        """Abschnitte löschen, deren Werte alle älter als before sind. Der jüngste betroffene Abschnitt bleibt also
        bis zu eine Abschnittslänge länger; dafür wird nichts entpackt und der Platz ist sofort frei."""
        c, cur = self._cur()
        try:
            rel, ts = self.t.q(unit), self._p(before)
            cur.execute("SELECT MAX(range_end) FROM timescaledb_information.chunks "
                        "WHERE hypertable_schema = current_schema() AND hypertable_name = %s AND range_end <= %s",
                        (unit.lower(), ts))
            end = cur.fetchone()[0]
            if end is None:
                return 0
            cur.execute(f"SELECT COUNT(*) FROM {rel} WHERE zeit < %s", (end,))
            n = int(cur.fetchone()[0] or 0)
            cur.execute(f"SELECT {self.t._fn('drop_chunks')}(%s::regclass, older_than => %s::timestamptz)", (rel, end))
            cur.fetchall()
            c.commit()
            return n
        finally:
            cur.close()
            c.rollback()


def _register():
    """Hinter PostgreSQL in TARGET_TYPES eintragen (gleiches dict-Objekt, das andere Module importiert haben)."""
    TimescaleTarget.fields = [*TimescaleTarget.fields, *_RET_FIELDS]
    _targets.TARGET_TYPES[TYPE_ID] = TimescaleTarget


_register()
