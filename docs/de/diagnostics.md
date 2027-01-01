# Verbindungstest und Diagnose

## Verbindung testen

Der Knopf **Verbindung testen** (in der Verbindung, im Dialog „Neue Verbindung“ und auf der Diagnose-Seite) prüft aus dem Container bzw. Dienst heraus Schritt für Schritt und nennt bei einem Fehler die wahrscheinliche Ursache:

| Stufe | Prüft | Typische Fehler |
|---|---|---|
| Adresse auflösen (DNS) | Hostname → IP | Name unbekannt, DNS im Docker-Netz |
| Ping | Erreichbarkeit | keine Route, anderes VLAN, Firewall (manche Geräte antworten nie auf Ping – dann nur Hinweis) |
| Port (TCP) bzw. serielle Schnittstelle | Port offen / Gerät vorhanden | *Connection refused* = Port zu oder Dienst aus, Zeitüberschreitung = Firewall |
| Protokoll-Verbindung | Anmeldung, Protokoll | falsches Passwort, PUT/GET aus, falsche Unit-ID |
| Testwert | Variablen einmal lesen | falsche Adressen |

* Getestet werden die Werte aus dem Formular, auch wenn sie noch nicht gespeichert sind.
* Angezeigt wird auch die **eigene Absender-IP** – wichtig für Firewall-Regeln und Freigaben im Gerät.
* UDP-Geräte (SNMP, KEBA, KNX-Tunneling) überspringen den Port-Test.
* Ping geht ohne Root (unprivilegiertes ICMP) oder wird übersprungen.
* Passwörter und Tokens in Fehlermeldungen werden durch `***` ersetzt.

**Docker-Hinweis:** Bei *No route to host* prüfen, ob das Gerät vom Server aus erreichbar ist. Mit eigenem Netz (macvlan/ipvlan, Unraid `br0`) erreicht der Container den Server selbst nicht.

## Diagnose-Seite

Reiter **Diagnose** (Admin und Bearbeiter), aktualisiert sich alle 5 s:

* **Verbindungen:** Status, Lesedauer (letzte / Ø / max der letzten 60), Abfrageintervall, Zyklen, verbunden seit, Neuverbindungen, Variablen mit Fehler, Test-Knopf. Liegt die Lesedauer nahe am Intervall, wird sie gelb markiert.
* **Datenbanken:** Schreib- und Eingangsrate (Datensätze/min, Mittel über 5 min), Pufferfüllstand, verworfene Datensätze, letzter Schreibzeitpunkt. Wächst der Puffer, ist die Eingangsrate höher als die Schreibrate.
* **Auslastung:** je Datenbank belegter Speicher, Wachstum pro Tag, Schätzung „voll in …“, Schreiblast und Schreibdauer, siehe [Datenbanken](databases.md#auslastung-der-datenbanken).
* **Fehler und Warnungen:** das dauerhafte Log, siehe [unten](#fehler-und-warnungen).
* **System:** Version, Laufzeit, Umgebung, freier Speicher im Datenordner.

## Hängende Verbindungen und Datenbanken

Bleibt eine Antwort aus, meldet der Collector das nach Sekunden in der Oberfläche, auf der Diagnose-Seite und im Log, auch wenn die Antwort später doch noch kommt.

| Was | Gilt als hängend nach |
|---|---|
| Lesen vom Gerät | 5 s, bei langsamen Geräten nach dem Dreifachen der üblichen Lesedauer |
| erster Lesevorgang nach dem Verbinden | 30 s |
| Laden der S7-Symboltabelle | 60 s |
| Schreiben in eine Datenbank | 10 s, bei langsamen nach dem Fünffachen der üblichen Schreibdauer; neue Werte werden gepuffert |

## Fehler und Warnungen

Das Log übersteht Neustarts und Updates. Es hält fest, welche Verbindung, Variable oder Datenbank wann welchen Fehler hatte, dazu Warnungen des Programms und dessen Starts. Spalten: Beginn, Ende (oder *besteht*), Stufe, Quelle, Variable, Anzahl, Meldung.

* **Filter:** Quelle, Stufe (Fehler, Warnung, Info), Suchtext in Variable oder Meldung, *Nur bestehende*. *Mehr anzeigen* lädt weitere Einträge (bis 1000 in der Tabelle).
* **Wiederholungen** ergeben einen Eintrag mit Beginn, Ende und Anzahl; kommt der Fehler innerhalb von 10 Minuten wieder, wird er fortgesetzt. Wechselt der Fehlertext einer Variable ständig, entstehen höchstens 5 neue Einträge in 10 Minuten, danach zählt der letzte weiter. Fällt eine ganze Verbindung aus, steht nur die Verbindung im Log, nicht jede Variable.
* **Export:** *XML exportieren* und *TXT exportieren* liefern alle Einträge zum gewählten Filter, Zeiten in der Zeitzone des Browsers. Für Skripte mit [API-Token](api.md): `GET /api/log/export?format=xml` (oder `txt`).
* **Speicherort:** `log.db` neben der `collector.db`, nicht Teil der [Sicherung](backup.md). Passwörter und Tokens in Adressen werden entfernt.
* Schnittstellen: `GET /api/v1/log` ([REST-API](api.md)) und `get_log` ([MCP](mcp.md)).

### Aufbewahrung der Logs

Karte **Aufbewahrung der Logs** (nur Admin). Es gilt, was zuerst erreicht ist; die ältesten Einträge werden dann gelöscht, noch bestehende Fehler bleiben.

| Einstellung | Standard | Bereich |
|---|---|---|
| Fehler und Warnungen behalten (Tage) | 90 | 0–3650, 0 = ohne zeitliche Grenze |
| Höchstens Einträge je Art (Verbindungen, Datenbanken, Programm) | 20000 | 1000–100000 |
| Änderungsprotokoll behalten (Tage) | 0 (ohne zeitliche Grenze) | 0–3650 |
| Höchstens Einträge im Änderungsprotokoll | 5000 | 1000–100000 |

Eine kürzere Aufbewahrung löscht sofort und endgültig (mit Rückfrage). Für Skripte: `GET`/`PUT /api/log/settings`.

Für externe Überwachung (Uptime Kuma, Prometheus, Docker-HEALTHCHECK) gibt es [`/health` und `/metrics`](monitoring.md).
