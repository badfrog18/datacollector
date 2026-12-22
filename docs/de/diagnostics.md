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
* **Letzte Fehler** je Verbindung und Datenbank und **letzte Warnungen** aus dem Protokoll.
* **System:** Version, Laufzeit, Umgebung, freier Speicher im Datenordner.

Für externe Überwachung (Uptime Kuma, Prometheus, Docker-HEALTHCHECK) gibt es [`/health` und `/metrics`](monitoring.md).
