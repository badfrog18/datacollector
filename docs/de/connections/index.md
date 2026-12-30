# Verbindungstypen

Jeder Typ hat eigene Einstellungen. Die Tabellen auf den Seiten werden direkt aus dem Programm erzeugt und stimmen deshalb immer mit der Oberfläche überein.

| Seite | Typen | Typische Geräte |
|---|---|---|
| [Siemens S7](s7.md) | S7CommPlus, PUT/GET | S7-1200 (auch G2), S7-1500, S7-300/400 |
| [Modbus](modbus.md) | Modbus TCP, Modbus RTU, Gerätevorlagen | Wechselrichter, Zähler, Wallboxen, Wärmepumpen |
| [MQTT](mqtt.md) | MQTT | Zigbee2MQTT, ioBroker, openWB, ESPHome, Tasmota |
| [OPC UA](opcua.md) | OPC UA | SPS, Leitsysteme, KEPServer |
| [BACnet/IP](bacnet.md) | BACnet/IP | Gebäudeleittechnik: Heizung, Lüftung, Klima, Zähler |
| [EtherNet/IP](ethernetip.md) | EtherNet/IP (CIP) | Allen-Bradley Logix/Micro800, Omron NJ/NX, CIP-Geräte |
| [KNX](knx.md) | KNXnet/IP, ETS-Import | KNX-IP-Schnittstellen und -Router |
| [SNMP](snmp.md) | SNMP v1/v2c/v3 | Router, Switches, NAS, USV |
| [Energie](energy.md) | Fronius Solar API, KEBA (UDP), go-e, evcc | Wechselrichter, Wallboxen |
| [Zähler-Leseköpfe](meter-readers.md) | SML/D0-Lesekopf, Tasmota-Lesekopf, AI-on-the-Edge | Strom-, Wasser-, Gaszähler |
| [Smart Home](smarthome.md) | Shelly, Tasmota, Home Assistant, IP-Symcon, Creality-3D-Drucker | Steckdosen, Relais, Sensoren, 3D-Drucker |
| [HTTP/REST (JSON)](http-json.md) | HTTP/REST | alles mit JSON-Schnittstelle |
| [Berechnet (Formel)](formula.md) | Formel | Eigenverbrauch, Summen, Differenzen aus anderen Werten |
| [SQL als Quelle](sql-source.md) | MSSQL, MariaDB, PostgreSQL | Werte aus anderen Datenbanken |
| [Simulator](simulator.md) | Simulator | Testwerte ohne Gerät |

## Allgemein

* **Variablen suchen** gibt es bei fast allen Typen. Gefundene Werte lassen sich nach Gruppen auf- und zuklappen, filtern und gesammelt übernehmen.
* Fehlt ein Wert in einem Zyklus (z. B. MQTT ohne neue Nachricht, SMA nachts), wird für diese Variable nichts geschrieben.
* Structs, Arrays und JSON-Objekte werden in einzelne Felder zerlegt (`Motor.Status.Ein`, `werte[0]`).
* Passwörter und Tokens zeigt die Oberfläche nie an. Ändert sich Adresse, Port oder Verschlüsselung einer Verbindung, muss das Passwort neu eingegeben werden.
* **Timeout:** höchstens 60 s, bei SQL als Quelle 300 s, beim SML/D0-Lesekopf 120 s. Größere Eingaben wirken nur bis zur Grenze.
* Verbindungstests und Suchen laufen höchstens 8 gleichzeitig, 16 weitere warten; darüber kommt „bitte gleich noch einmal“ (429).

## Eigene Gerätevorlagen

Bei jeder Verbindung speichert **Als Vorlage speichern …** die Variablen (alle oder nur die ausgewählten) mit Adresse, Datentyp, Byte-Reihenfolge, Faktor, Offset, Einheit, Zähler- und Schreibeinstellungen – ohne IP, Benutzer, Passwörter, Tags oder Measurement.

* **Gerätevorlagen** unter der Verbindungsliste: alle eigenen Vorlagen mit Export (JSON), Umbenennen, Löschen und Import. Eingebaute Modbus-Vorlagen lassen sich als Ausgangspunkt exportieren.
* **Modbus:** eigene Vorlagen erscheinen in der Auswahl *Gerätevorlage* als „Eigene: …“ (Modbus TCP und RTU teilen sich die Vorlagen). Adressen stehen 0-basiert in der Vorlage und werden an die Adressierung der Verbindung angepasst.
* **Alle anderen Typen** (außer SQL als Quelle): beim Anlegen *Variablen aus eigener Gerätevorlage*, bei bestehenden Verbindungen **Aus Vorlage …**.
* **Import** prüft jede Datei: höchstens 1 MB, nur JSON, `format: "datacollector-template"`, jeder Parameter gegen das Schema des Verbindungstyps. Passwort-Felder und unbekannte Parameter werden verworfen und gemeldet. Höchstens 2000 Variablen je Vorlage, 200 Vorlagen.
* Vorlagen stecken in den Einstellungen und sind daher in der [Konfig-Sicherung](../backup.md) enthalten.
