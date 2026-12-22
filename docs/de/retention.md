# Aufbewahrung und Verdichtung

Je Datenbank (Reiter **Datenbanken**, nur Admin) lassen sich alte Rohwerte zusammenfassen und sehr alte löschen. **Standardmäßig aus** – nichts wird ohne Bestätigung verändert.

## Stufen

| Einstellung | Standard | Wirkung |
|---|---|---|
| Rohwerte behalten (Tage) | `30` | so lange bleiben alle geschriebenen Werte unverändert |
| Danach verdichten auf | `1 min` | Mittelwert je 1/5/15 min oder 1 h |
| Stundenmittel ab (Tage, 0 = aus) | `365` | zweite Stufe: Stundenmittel |
| Löschen nach (Tage, 0 = nie) | `0` | löscht alle Werte dieses Ziels, die älter sind |

* **Zähler-Variablen** bekommen den **Höchstwert** statt des Mittelwerts, damit Verbrauchsbalken stimmen.
* Verdichtete Werte landen in **derselben Tabelle bzw. InfluxDB-Serie** mit dem Zeitstempel am Intervallanfang. Verlauf, Ansichten, Berichte und [Grafana-Dashboards](grafana.md) funktionieren ohne Änderung.
* **InfluxDB:** Ganzzahl-Felder bleiben Ganzzahl, Bool/Text = letzter Wert je Intervall. Gelöscht wird nur je Measurement und `connection`-Tag – Daten anderer Programme im selben Bucket bleiben. Das Token braucht Schreibrecht (Löschen gehört dazu).
* **SQL Zeilenformat:** Textzeilen bleiben unverändert, Bool (1/0) wird zum Anteil, die Spalte `einheit` bleibt erhalten. **Spaltenformat:** Textspalten = ein Wert je Intervall.

## Vorschau und Bestätigung

1. Einstellungen am Ziel speichern.
2. **Vorschau**: ältester Wert und betroffene Werte je Stufe.
3. **Bestätigen** – erst dann läuft die Verdichtung.

Jede Änderung an Tagen/Intervall oder am Ort der Daten (Server, Datenbank, Bucket, Tabelle, Format) braucht eine neue Bestätigung. Bestätigen und manuelles Starten stehen im Änderungsprotokoll.

## Ablauf und Sicherheit

* Läuft stündlich im Hintergrund, höchstens 10 min am Stück; wöchentlich wird alles erneut geprüft (z. B. später nachgeschriebener Puffer).
* **SQL:** Lesen, Löschen und Einfügen eines 6-h-Abschnitts in einer Transaktion.
* **InfluxDB:** verdichtete Werte werden vor dem Löschen als Journal auf die Platte geschrieben (`<Puffer>/verdichtung_<id>.json`) und nach einem Absturz nachgeschrieben.
* Fehler erscheinen beim Ziel und werden über die [Benachrichtigung](notifications.md) gemeldet.

!!! warning "Nicht umkehrbar"
    Verdichtete und gelöschte Rohwerte lassen sich nicht wiederherstellen. Vorher die Datenbank sichern, wenn die Rohdaten noch gebraucht werden.

## Index auf `zeit` (SQL, bestehende Tabellen)

Neue Tabellen bekommen automatisch einen Index auf `zeit`, damit Verdichten und Löschen nicht jeden Abschnitt die ganze Tabelle lesen. **Bestehende Tabellen** bekommen ihn nicht automatisch. Einmalig anlegen, bei großen Tabellen dauert das und läuft am besten außerhalb der Hauptzeit:

* PostgreSQL: `CREATE INDEX IF NOT EXISTS "iz_<tabelle>" ON "<tabelle>" (zeit);`
* MariaDB: `` CREATE INDEX iz_zeit ON `<tabelle>` (zeit); ``
* SQL Server: `CREATE INDEX [iz_<tabelle>] ON [<tabelle>] (zeit);`

MSSQL schreibt verdichtete Werte per Bulk Copy; scheitert das, wird der Abschnitt zurückgerollt und per INSERT geschrieben.
