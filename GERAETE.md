# Unterstützte Geräte und Verbindungen

Stand: v0.20.0 (Dezember 2026). Diese Liste zeigt, welche Geräte der Datencollector lesen kann, über welche Schnittstelle und wie weit das geprüft ist.

**Teststand**
* ✅ **Echt im Einsatz:** im eigenen Betrieb an echter Hardware bzw. echtem Dienst bestätigt.
* 🧪 **Testserver:** gegen einen echten Server der jeweiligen Software geprüft (z. B. Mosquitto, OPC-UA-Server, Datenbank-Container) oder gegen eine Nachbildung der Geräte-Schnittstelle nach Herstellerdoku. An echter Hardware ist das noch nicht bestätigt.
* 📄 **Nach Doku:** Registerliste bzw. API aus der Herstellerdokumentation, ohne Gerät geprüft.

Wer ein Gerät erfolgreich (oder erfolglos) betreibt: bitte als Issue melden, dann wird der Teststand hier nachgetragen.

## Steuerungen (SPS) und Industrie

| Gerät | Verbindung | Schnittstelle | Teststand |
|---|---|---|---|
| Siemens S7-1200 (auch G2), S7-1500 | Siemens S7 (S7CommPlus) | TCP 102, optional TLS, symbolisch | ✅ (S7-1214C G2) |
| Siemens S7-300/400, S7-1200/1500 mit PUT/GET | Siemens S7 (PUT/GET, klassisch) | TCP 102, absolute Adressen | 🧪 |
| Jede Modbus-TCP-Steuerung bzw. jedes Modbus-TCP-Gerät | Modbus TCP | TCP 502 | 🧪 |
| Jedes Modbus-RTU-Gerät | Modbus RTU (RS485) | USB-RS485-Adapter oder RS485-zu-TCP | 🧪 |
| OPC-UA-Server (SPS, Leitsysteme, Gateways) | OPC UA | TCP 4840, None/Sign/SignAndEncrypt | 🧪 |
| Netzwerkgeräte (Router, Switches, z. B. UniFi), NAS (Synology), USV, Drucker | SNMP v1/v2c/v3 mit automatischer Erkennung (Ports, Datenrate, CPU, RAM, Temperaturen, USV) | UDP 161 | ✅ (UniFi UDM Pro SE) |
| Allen-Bradley ControlLogix, CompactLogix, GuardLogix, Micro800 | EtherNet/IP (CIP), Steuerung „Allen-Bradley Logix / Micro800“: symbolische Tags inkl. Strukturen, Arrays, Programm-Tags; Tag-Liste durchsuchen | TCP 44818 | 📄 (Bibliothek pycomm3, Plugin mit Attrappe geprüft) |
| Omron NJ/NX | EtherNet/IP (CIP), Steuerung „Omron NJ/NX“: als Netzwerkvariable veröffentlichte globale Variablen | TCP 44818 | 🧪 (Nachbildung nach CIP-Spezifikation) |
| Beliebige EtherNet/IP-Geräte (Antriebe, Gateways, E/A-Knoten) | EtherNet/IP (CIP), Steuerung „Generisch“: Objekt-Attribute als @Klasse/Instanz/Attribut | TCP 44818 | 🧪 (Nachbildung nach CIP-Spezifikation) |

## Gebäudeautomation

| Gerät | Verbindung | Schnittstelle | Teststand |
|---|---|---|---|
| KNX über IP-Schnittstelle (MDT, Weinzierl, Gira, Siemens, ABB …) | KNX (KNXnet/IP), Tunneling UDP/TCP, Gruppenadressen per ETS-Import | UDP/TCP 3671, optional KNX IP Secure | ✅ (MDT SCN-IP000.03, Tunneling UDP) |
| KNX-IP-Router | KNX (KNXnet/IP), Routing | Multicast 224.0.23.12 | 🧪 |
| BACnet/IP-Geräte der Gebäudeleittechnik (Regler, Zähler, Gateways), MS/TP-Geräte hinter BACnet-Router | BACnet/IP: Present_Value und andere Eigenschaften, gebündelt per ReadPropertyMultiple; Objektliste durchsuchen | UDP 47808 | 🧪 (BACpypes3-Testgerät) |

## Wechselrichter und Zähler (PV)

| Gerät | Verbindung | Schnittstelle | Teststand |
|---|---|---|---|
| Fronius Symo/Primo/Gen24/Tauro | Fronius (Solar API) | HTTP, ohne Anmeldung | 🧪 |
| Fronius (Wechselrichter) | Modbus TCP, Vorlage „Fronius (SunSpec Float)“ | TCP 502 | 📄 |
| Fronius Smart Meter | Modbus TCP, Vorlage „Fronius Smart Meter (Unit-ID 200)“ | über den Wechselrichter | 📄 |
| SMA Wechselrichter | Modbus TCP, Vorlage „SMA (Unit-ID 3)“ | TCP 502 | 📄 |
| SolarEdge und andere SunSpec-Geräte | Modbus TCP, Vorlage „SolarEdge / SunSpec Int+SF“ | TCP 502 | 📄 |
| Eastron SDM630 / SDM120 / SDM72 | Modbus RTU oder TCP, Vorlage „Eastron“ | RS485 bzw. Gateway | 📄 |
| Siemens SENTRON PAC2200, PAC2200CLP | Modbus TCP oder RTU, Vorlage „Siemens SENTRON PAC2200 / PAC2200CLP“ | TCP 502 bzw. RS485 (je nach Ausführung) | 📄 |
| Siemens SENTRON PAC3200, PAC3200T | Modbus TCP oder RTU, Vorlage „Siemens SENTRON PAC3200 / PAC3200T“ | TCP 502, RS485 mit Erweiterungsmodul | 📄 |
| Siemens SENTRON PAC3220 (Ethernet), PAC3120 (RS485) | Modbus TCP bzw. RTU, Vorlage „Siemens SENTRON PAC3120 / PAC3220“ | TCP 502 bzw. RS485 | 📄 |
| Siemens SENTRON PAC4200 | Modbus TCP oder RTU, Vorlage „Siemens SENTRON PAC4200“ | TCP 502, RS485 mit Erweiterungsmodul | 📄 |
| Siemens SENTRON PAC4220 | Modbus TCP oder RTU, Vorlage „Siemens SENTRON PAC4220“ | TCP 502, RS485 mit Erweiterungsmodul | 📄 |
| Siemens SENTRON PAC5100, PAC5200 | Modbus TCP, Vorlage „Siemens SENTRON PAC5100 / PAC5200“; Energie als Zählimpulse × Energie je Impuls (Formel-Variable) | TCP 502 | 📄 |
| Siemens SENTRON PAC3100, PAC1020 | Modbus RTU, Vorlage „Siemens SENTRON PAC3100“ bzw. „PAC1020“ | RS485, ab Werk 19200 Baud 8N2, Adresse 126 (PAC3100) | 📄 |
| Siemens SENTRON 7KT PAC1600: 7KT1651/1652 (1-phasig), 7KT1661/1662 (5 A), 7KT1665/1666 (80 A) | Modbus RTU, je eine Vorlage „Siemens SENTRON PAC1600 …“ | RS485, ab Werk 9600 Baud 8N1, Adresse 1 | 📄 |
| Huawei SUN2000 (mit Smart Meter, LUNA2000) | Modbus TCP, Vorlage „Huawei SUN2000“ | TCP 502 über SDongle, Unit-ID 1 | 📄 |
| Kostal Plenticore / PLENTICORE plus / G3 | Modbus TCP, Vorlage „Kostal Plenticore“ | TCP 1502, Unit-ID 71 | 📄 |
| Victron GX (Cerbo GX, Venus OS) | Modbus TCP, Vorlage „Victron GX System“ | TCP 502, Unit-ID 100 | 📄 |
| Sungrow SH-Hybrid (RT/RS) | Modbus TCP, Vorlage „Sungrow SH Hybrid“ | TCP 502 (LAN bzw. WiNet-S), Unit-ID 1 | 📄 |
| SolaX X1/X3 Hybrid G3/G4 | Modbus TCP oder RTU, Vorlage „SolaX X1/X3 Hybrid G3/G4“ | TCP 502 bzw. RS485, Unit-ID 1 | 📄 |
| GoodWe ET/EH/BT/BH | Modbus TCP oder RTU, Vorlage „GoodWe Hybrid“ | TCP 502 (LAN-Modul), Unit-ID 247 | 📄 |
| Growatt MIN/MIC/MOD/SPH u. a. | Modbus RTU, Vorlage „Growatt (Protokoll V1.24)“ | RS485, Unit-ID 1 | 📄 |
| Stromzähler mit SML (z. B. EMH, ISKRA, EasyMeter, DZG) | Stromzähler (SML/D0-Lesekopf) | IR-Lesekopf an USB oder TCP | 🧪 |
| Stromzähler mit D0 (IEC 62056-21) | Stromzähler (SML/D0-Lesekopf) | IR-Lesekopf an USB oder TCP | 🧪 |
| WLAN-Lesekopf mit Tasmota (z. B. Hichi, bitShake) | Stromzähler (WLAN-Lesekopf, Tasmota) | HTTP | 🧪 |
| Wasser- und Gaszähler mit ESP32-CAM | Wasser-/Gaszähler (AI-on-the-Edge) | HTTP | 🧪 |

Zählerstände (Strom Bezug/Einspeisung, Wasser, Gas, Wärme) jeder Quelle lassen sich als **Zähler** kennzeichnen: Verbrauch je Stunde/Tag/Woche/Monat/Jahr als Balken, Überlauf, Zählertausch und Ausreißer werden ausgeglichen (siehe README, *Zähler*). Leseköpfe und AI-on-the-Edge sind beim Variablen-Suchen schon vorbelegt.

## Wallboxen und Laden

| Gerät | Verbindung | Schnittstelle | Teststand |
|---|---|---|---|
| KEBA KeContact P20/P30 c- und x-Serie | KEBA Wallbox (UDP) | UDP 7090 | 🧪 |
| KEBA P30 x-Serie / P40 | Modbus TCP, Vorlage „KEBA“ | TCP 502, Unit-ID 255 | 📄 |
| go-e Charger (HOMEfix, HOME+, Gemini) | go-e Charger | HTTP API v1/v2 | 🧪 |
| Alfen Eve | Modbus TCP, Vorlage „Alfen Eve“ | TCP 502 | 📄 |
| Phoenix Contact / Wallbe | Modbus TCP, Vorlage „Phoenix Contact / Wallbe“ | TCP 502 | 📄 |
| Webasto Unite / Vestel EVC04 | Modbus TCP, Vorlage „Webasto Unite / Vestel“ | TCP 502 | 📄 |
| Webasto Next | Modbus TCP, Vorlage „Webasto Next“ | TCP 502 | 📄 |
| Mennekes AMTRON Compact 2.0s | Modbus TCP, Vorlage „Mennekes“ | TCP 502 | 📄 |
| openWB | MQTT (openWB-Broker) | MQTT | 📄 |
| evcc (alle von evcc unterstützten Wallboxen, Fahrzeuge, Zähler) | evcc | HTTP API | 🧪 |
| ABL, Easee und weitere | über evcc | HTTP API | 📄 |

## Wärmepumpen

| Gerät | Verbindung | Schnittstelle | Teststand |
|---|---|---|---|
| Lambda EU-L | Modbus TCP, Vorlage „Lambda Wärmepumpe EU-L“ | TCP 502, Unit-ID 1 | 📄 |
| iDM mit Navigator 2.0 | Modbus TCP, Vorlage „iDM Wärmepumpe Navigator 2.0“ | TCP 502, Unit-ID 1 | 📄 |
| Stiebel Eltron mit WPM 3/3i/4 und ISG web/plus | Modbus TCP, Vorlage „Stiebel Eltron WPM über ISG“ | TCP 502, Unit-ID 1 | 📄 |
| Nibe S-Serie (S1155/S1255/S1156/S1256/S320/S325/S330/S332) | Modbus TCP, Vorlage „Nibe S-Serie“ | TCP 502, Unit-ID 1 | 📄 |

Nicht als Vorlage: **Nibe F-Serie** (Registerliste je Modell über MODBUS 40, mit Modbus TCP/RTU und eigener Liste anbindbar), **Stiebel Eltron LWZ** (andere Registerliste), **Ochsner** (keine öffentliche Registerliste gefunden), **Viessmann** und **Daikin** (Modbus nur über Zusatz-Gateways mit eigener Datenpunktliste), **Vaillant** (kein Modbus, nur eBUS bzw. Cloud).

## Smart Home und Gateways

| Gerät | Verbindung | Schnittstelle | Teststand |
|---|---|---|---|
| Shelly (Gen1, Gen2/Plus/Pro) | Shelly | HTTP | 🧪 |
| Tasmota-Geräte | Tasmota | HTTP | 🧪 |
| Home Assistant (alle Entitäten) | Home Assistant | REST API mit Token | 🧪 |
| IP-Symcon (alle Variablen) | IP-Symcon | JSON-RPC | 🧪 |
| Alles mit MQTT (Zigbee2MQTT, ioBroker, Node-RED, ESPHome …) | MQTT | MQTT, optional TLS | ✅ |
| Alles mit JSON-Schnittstelle | HTTP/REST (JSON) | HTTP(S), Basic/Digest/Token | 🧪 |

## 3D-Drucker

| Gerät | Verbindung | Schnittstelle | Teststand |
|---|---|---|---|
| Creality mit Creality OS: K2 Pro, K2 Plus, K2, K1, K1C, K1 Max, Hi, Ender-3 V3 | Creality 3D-Drucker (K1/K2): Temperaturen Ist/Soll (Düse, Bett, Kammer), Status, Fortschritt, Restzeit, Datei, Lüfter, Fehler. Nur lesen. | WebSocket TCP 9999, ohne Root, ohne Anmeldung | ✅ (K2 Pro, Display-Firmware 1.1.8.3); andere Modelle 🧪 (Nachbildung nach Community-Mitschnitten, Schnittstelle nicht offiziell dokumentiert) |

## Datenbanken als Quelle

| Datenbank | Verbindung | Teststand |
|---|---|---|
| Microsoft SQL Server | SQL-Abfrage (nur lesen) | 🧪 |
| MariaDB / MySQL | SQL-Abfrage (nur lesen) | 🧪 |
| PostgreSQL | SQL-Abfrage (nur lesen) | 🧪 |
| Simulator (Testwerte) | Simulator | ✅ |
| Formel-Variablen (aus anderen Verbindungen berechnet) | Berechnet (Formel) | 🧪 |

## Ziele (wohin geschrieben wird)

| Datenbank | Teststand |
|---|---|
| InfluxDB 2.x | ✅ (Unraid, InfluxDB 2.10) |
| InfluxDB 3.x (Core/Enterprise) | 🧪 (InfluxDB 3 Core 3.12.4, Enterprise ungetestet) |
| Microsoft SQL Server | 🧪 (Zeilen- und Spaltenformat, eine oder mehrere Tabellen) |
| MariaDB / MySQL | 🧪 |
| PostgreSQL | 🧪 |
| TimescaleDB (PostgreSQL) | 🧪 (TimescaleDB 2.32 auf PostgreSQL 18, Zeilen- und Spaltenformat) |

## Quellen der Registerlisten (Wechselrichter, Messgeräte und Wärmepumpen)

Register aus der Herstellerdoku, abgeglichen mit quelloffenen Umsetzungen, die mit echten Geräten im Einsatz sind:

| Vorlage | Herstellerdoku | Abgeglichen mit |
|---|---|---|
| Huawei SUN2000 | Solar Inverter Modbus Interface Definitions | huawei-solar-lib, evcc |
| Kostal Plenticore | KOSTAL Interface MODBUS (TCP) & SunSpec | evcc, kostal-modbusquery |
| Victron GX | CCGX Modbus-TCP register list (Victron, Repo dbus_modbustcp) | evcc |
| Sungrow SH | Communication Protocol of Residential Hybrid Inverter | evcc, Sungrow-SHx-Inverter-Modbus-Home-Assistant |
| SolaX X1/X3 Hybrid | SolaX Hybrid X1/X3 Modbus TCP/RTU | evcc, homeassistant-solax-modbus |
| GoodWe Hybrid | GoodWe ARM Modbus Protocol (ET/EH/BT/BH) | evcc, goodwe |
| Growatt | Growatt Inverter Modbus RTU Protocol V1.20/V1.24 | evcc, Growatt-Local-Modbus |
| Lambda EU-L | Lambda Modbus Beschreibung und Protokoll | openHAB Lambda-Binding |
| iDM Navigator 2.0 | iDM Modbus TCP Navigator 2.0 | hacs-idm-heatpump |
| Stiebel Eltron WPM | Stiebel Eltron ISG Modbus TCP/IP | pystiebeleltron |
| Nibe S-Serie | Nibe Modbus-Registerliste (Export aus dem Gerät bzw. ModbusManager) | nibe (Python) |
| SENTRON PAC2200 / PAC2200CLP | Gerätehandbücher L1V30415167B-06 und L1V30820585B, Anhang Modbus | easymodbus.com, proxus.io |
| SENTRON PAC3200 / PAC3200T | Gerätehandbuch A5E01168664B-04, Tabelle 3-6; PAC3200T: Gerätehandbuch, Anhang A.1 (Offsets 35–117 geprüft) | easymodbus.com (mit Siemens-Beispielen für S7 und LOGO!) |
| SENTRON PAC3120 / PAC3220 | Gerätehandbuch L1V30425208F/002, Anhang A.1 | proxus.io |
| SENTRON PAC4200 | Systemhandbuch PAC4200, Anhang A.2 | proxus.io |
| SENTRON PAC4220 | Gerätehandbuch L1V30827278B_RS-AC/005, Anhang A.1 | – |
| SENTRON 7KT PAC1600 | Gerätehandbuch 2514284147-07, Kap. 6.4 | ioBroker.siemens-power (Adresse − 1 und max. 32 Register, am 7KT1666 ermittelt) |
| SENTRON PAC5100 / PAC5200 | Communication Manual E50417-C1040-C568-A1 | Registerzählung ab 1 laut baugleicher Liste des SICAM P850/P855 |
| SENTRON PAC3100, PAC1020 | Gerätehandbücher, Tabellen A-7 bzw. A-4 | – |

Vorzeichen (Bezug/Einspeisung, Laden/Entladen) und Wortreihenfolge stehen im Variablennamen bzw. sind in der Vorlage voreingestellt. Bei unplausiblen 32-Bit-Werten die Wortreihenfolge der Variable umstellen.

## In Arbeit bzw. geplant

| Gerät / Schnittstelle | Geplant als |
|---|---|
| BACnet/IP | eigene Verbindung |
| EtherNet/IP (Allen-Bradley u. a.) | eigene Verbindung |

Geräte ohne eigene Vorlage lassen sich meist trotzdem anbinden: mit **Modbus TCP/RTU** und der Registerliste des Herstellers, per **MQTT** oder **HTTP/REST (JSON)**.
