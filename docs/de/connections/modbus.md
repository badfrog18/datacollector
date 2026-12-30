# Modbus TCP und Modbus RTU

## Modbus TCP

* Verbindung: IP, Port (502), Unit-ID, Byte-/Wortreihenfolge für 32/64-Bit-Werte (meist ABCD, z. B. SMA, Fronius; manche Geräte CDAB).
* **Adressierung:** „0-basiert“ = Adresse wie im Protokoll. Zählt das Handbuch ab 1 („Register 1“ = erstes Register), „1-basiert“ wählen. Alte Schreibweise 30001/40001 (3 = Input-, 4 = Holding-Register): führende Ziffer weglassen und den *Registertyp* wählen, also 40001 → Holding Register, Adresse 1, 1-basiert.
  Ausnahme: SunSpec-Geräte (Fronius, SolarEdge) und SMA verwenden echte Registernummern wie 40071 oder 30775 – diese direkt mit „0-basiert“ eintragen (die Gerätevorlagen machen das automatisch).
* Variable: Registertyp (Holding FC3, Input FC4, Coil FC1, diskreter Eingang FC2), Adresse, Datentyp (INT16 … FLOAT64, BOOL, STRING). BOOL aus Register: Bit 0–15 angeben. Reihenfolge und Unit-ID lassen sich pro Variable überschreiben.
* Benachbarte Register werden in einer Anfrage gelesen (max. 120). Lehnt das Gerät einen Block wegen nicht belegter Register ab (z. B. Siemens PAC), liest der Collector die lückenlosen Teilblöcke. Erlaubt das Gerät nur einen Wert je Anfrage (z. B. KEBA), wird einzeln gelesen. Er merkt sich das.
* **Skalierungsregister (SunSpec):** Wert = Rohwert × 10^SF. **Ungültiger Rohwert** (z. B. `0x8000`) wird nicht geschrieben.

## Modbus RTU (RS485)

* **Seriell:** USB-RS485-Adapter, z. B. `/dev/ttyUSB0` (Linux/Pi/Docker) oder `COM3` (Windows); Baudrate, Parität, Stoppbits laut Gerät.
* Als Schnittstelle sind nur Gerätenamen erlaubt, keine Adressen wie `socket://` oder `rfc2217://`. Für Netzwerk-Gateways *RTU über TCP* wählen (RFC 2217 wird nicht unterstützt, im Gateway reines TCP einstellen).
* **RTU über TCP:** für Gateways (Waveshare, USR …), die RTU-Telegramme unverändert über TCP weitergeben. Gateways, die auf Modbus TCP übersetzen, als *Modbus TCP* anlegen.
* Mehrere Geräte am selben Bus: eine Verbindung, bei den Variablen **Unit-ID abweichend** setzen. Mehrere Verbindungen auf derselben Schnittstelle teilen sich den Anschluss.
* **Docker/Unraid:** Adapter als *Device* durchreichen, am besten `/dev/serial/by-id/…`. **Raspberry Pi:** der Dienstbenutzer ist automatisch in der Gruppe `dialout`.

## Gerätevorlagen

In der Verbindung eine **Gerätevorlage** wählen; **Variablen suchen** listet dann die passenden Register mit Datentyp und Faktor.

| Vorlage | Unit-ID | Hinweise |
|---|---|---|
| SMA Wechselrichter | 3 | Modbus im Gerät einschalten. Nachts liefert SMA „ungültig“ – wird nicht geschrieben. |
| Fronius (SunSpec Float) | 1 | Im Wechselrichter „Datenexport über Modbus: TCP“ und **SunSpec Model Type: float**. |
| Fronius Smart Meter | 200 | Zähler am Fronius, abgefragt über dessen IP. |
| SolarEdge / SunSpec Int+SF | 1 | SunSpec mit Ganzzahl + Skalierungsfaktor. |
| Eastron SDM630/SDM120/SDM72 | 1 | Stromzähler, meist RS485. |
| KEBA P30 x-Serie / P40 | 255 | Wallbox, siehe [Energie](energy.md). |
| Alfen Eve | 1 | „Active Load Balancing → Modbus TCP“ aktivieren. |
| Phoenix Contact / Wallbe | 255 | EV-CC/EM-CP-PP-ETH, Modbus per DIP-Schalter/Weboberfläche. |
| Webasto Unite / Vestel EVC04 | 255 | Load Management → Modbus TCP. |
| Webasto Next | 255 | Modbus in App/Weboberfläche aktivieren. |
| Mennekes AMTRON Compact 2.0s | 50 | Modbus TCP in der Weboberfläche. |
| Huawei SUN2000 | 1 | Über SDongle/Smart Dongle. Netz-/Akkuwerte nur mit Smart Meter (DTSU666-H) bzw. LUNA2000. |
| Kostal Plenticore / plus / G3 | 71 | **Port 1502.** Wortreihenfolge ab Werk CDAB. |
| Victron GX (Cerbo GX, Venus OS) | 100 | Modbus TCP im GX-Gerät einschalten. |
| Sungrow SH-Hybrid (RT/RS) | 1 | 32-Bit-Werte mit niederwertigem Wort zuerst. |
| SolaX X1/X3 Hybrid G3/G4 | 1 | Spannung L2/L3 nur bei X3. G5/G6 und X1-Mini weichen ab. |
| GoodWe ET/EH/BT/BH | 247 | Nur mit LAN-Modul bzw. Firmware mit Modbus TCP; ältere WLAN-Sticks sprechen nur UDP 8899. |
| Growatt (Protokoll V1.24) | 1 | Meist RS485 (9600 Baud) über Modbus RTU. |
| Lambda EU-L | 1 | Erstes Modul (Wärmepumpe 1, Boiler 1, Heizkreis 1). Energiezähler bei unplausiblen Werten auf CDAB stellen. |
| iDM Navigator 2.0 | 1 | Modbus TCP im Navigator freischalten. |
| Stiebel Eltron WPM über ISG | 1 | ISG web/plus nötig. Gesamtzähler = kWh-Anteil + 1000 × MWh-Anteil. Lüftungsgeräte (LWZ) nicht. |
| Nibe S-Serie | 1 | S1155/S1255/S1156/S1256/S320/S325/S330/S332, SMO S40 mit eingebautem Modbus TCP. |
| Siemens SENTRON PAC2200, PAC3200, PAC3120/3220, PAC4200, PAC4220 | laut Gerät | Messgeräte 7KM, Modbus TCP bzw. RS485 (je nach Ausführung). |
| Siemens SENTRON PAC5100/PAC5200 | laut Gerät | Energie nur als Zählimpulse: kWh = `impulse_bezug` × `energie_je_impuls` / 1000 ([Formel-Variable](formula.md)). |
| Siemens SENTRON PAC3100, PAC1020 | laut Gerät (PAC3100 ab Werk 126) | RS485, PAC3100 ab Werk 19200 Baud 8N2. |
| Siemens SENTRON 7KT PAC1600 (3 Vorlagen) | 1 | RS485, ab Werk 9600 Baud 8N1. |

Die Vorlagen ab Huawei sind nach Herstellerdoku erstellt und noch nicht an echter Hardware getestet (📄 in der [Geräteliste](https://github.com/badfrog18/datacollector/blob/main/GERAETE.md)). Rückmeldungen bitte als GitHub-Issue.

## Einstellungen

<!-- AUTO:conn:modbus_tcp -->
**Modbus TCP** – Wechselrichter, Zähler, Wärmepumpen usw. über Modbus TCP (Port 502). Gerätevorlagen für Wechselrichter, Zähler, Wallboxen und Wärmepumpen.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| IP-Adresse (Pflichtfeld) |  |  |
| Port | `502` |  |
| Unit-ID / Slave-ID | `1` | SMA: 3, Fronius/SolarEdge: 1 |
| Gerätevorlage | `keine` | Mit Vorlage listet 'Variablen suchen' die passenden Register zum Übernehmen · Auswahl: `keine`, `SMA Wechselrichter (Unit-ID 3)`, `Fronius (SunSpec Float)`, `SolarEdge / SunSpec Int+SF`, `Fronius Smart Meter (über Wechselrichter, Unit-ID 200)`, `Eastron SDM630/SDM120/SDM72 Zähler`, `KEBA P30 x-Serie / P40 Wallbox (Unit-ID 255)`, `Alfen Eve Wallbox (Unit-ID 1)`, `Phoenix Contact / Wallbe Wallbox (Unit-ID 255)`, `Webasto Unite / Vestel EVC04 Wallbox (Unit-ID 255)`, `Webasto Next Wallbox (Unit-ID 255)`, `Mennekes AMTRON Compact 2.0s Wallbox (Unit-ID 50)`, `Huawei SUN2000 Wechselrichter (Unit-ID 1)`, `Kostal Plenticore Wechselrichter (Unit-ID 71, Port 1502)`, `Victron GX System (Unit-ID 100)`, `Sungrow SH Hybrid-Wechselrichter (Unit-ID 1)`, `SolaX X1/X3 Hybrid G3/G4 (Unit-ID 1)`, `GoodWe ET/EH/BT/BH Hybrid (Unit-ID 247)`, `Growatt Wechselrichter (Protokoll V1.24, Unit-ID 1)`, `Lambda Wärmepumpe EU-L (Unit-ID 1)`, `iDM Wärmepumpe Navigator 2.0 (Unit-ID 1)`, `Stiebel Eltron Wärmepumpe WPM über ISG (Unit-ID 1)`, `Nibe Wärmepumpe S-Serie (Unit-ID 1)`, `Siemens SENTRON PAC2200 / PAC2200CLP`, `Siemens SENTRON PAC3200 / PAC3200T`, `Siemens SENTRON PAC3120 / PAC3220`, `Siemens SENTRON PAC4200`, `Siemens SENTRON PAC4220`, `Siemens SENTRON PAC5100 / PAC5200`, `Siemens SENTRON PAC3100 (RS485)`, `Siemens SENTRON PAC1020 (RS485)`, `Siemens SENTRON PAC1600 7KT1651/7KT1652 (RS485)`, `Siemens SENTRON PAC1600 7KT1661/7KT1662 (RS485)`, `Siemens SENTRON PAC1600 7KT1665/7KT1666 (RS485)` |
| Byte-/Wortreihenfolge | `ABCD (Big Endian)` | Für 32/64-Bit-Werte. Meist ABCD, manche Geräte CDAB. · Auswahl: `ABCD (Big Endian)`, `CDAB (Word Swap)`, `BADC (Byte Swap)`, `DCBA (Little Endian)` |
| Adressierung | `0-basiert` | 1-basiert: Adresse 1 im Handbuch = Register 0 im Protokoll · Auswahl: `0-basiert`, `1-basiert` |
| Timeout (s) | `3` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Registertyp | `Holding Register (FC3)` | Auswahl: `Holding Register (FC3)`, `Input Register (FC4)`, `Coil (FC1)`, `Diskreter Eingang (FC2)` |
| Adresse (Pflichtfeld) |  | Registernummer laut Handbuch |
| Datentyp | `UINT16` | Auswahl: `INT16`, `UINT16`, `INT32`, `UINT32`, `FLOAT32`, `INT64`, `UINT64`, `FLOAT64`, `BOOL`, `STRING` |
| Bit (nur BOOL aus Register) |  | 0–15, leer = Bit 0 |
| Länge (Register, nur STRING) | `8` |  |
| Reihenfolge abweichend | `wie Verbindung` | Auswahl: `wie Verbindung`, `ABCD (Big Endian)`, `CDAB (Word Swap)`, `BADC (Byte Swap)`, `DCBA (Little Endian)` |
| Unit-ID abweichend |  | Leer = wie Verbindung |
| Skalierungsregister (SunSpec) |  | Adresse eines INT16-Skalierungsfaktors: Wert = Rohwert × 10^SF. Leer = keiner |
| Ungültiger Rohwert |  | z. B. 0x8000 oder 0xFFFFFFFF: dieser Wert wird nicht geschrieben |
<!-- /AUTO -->

<!-- AUTO:conn:modbus_rtu -->
**Modbus RTU (RS485)** – Zähler, Wärmepumpen, Wechselrichter usw. am RS485-Bus – über einen USB-RS485-Adapter oder ein Modbus-RTU-über-TCP-Gateway. Mehrere Geräte am Bus: Unit-ID pro Variable setzen.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| Anschluss | `Seriell (RS485-Adapter)` | Auswahl: `Seriell (RS485-Adapter)`, `RTU über TCP (Gateway)` |
| Schnittstelle |  | Linux/Docker: /dev/ttyUSB0 (Gerät an den Container durchreichen), Windows: COM3 |
| Gateway-IP (nur RTU über TCP) |  |  |
| Gateway-Port | `502` |  |
| Baudrate | `9600` | Auswahl: `1200`, `2400`, `4800`, `9600`, `19200`, `38400`, `57600`, `115200` |
| Parität | `keine (N)` | Auswahl: `keine (N)`, `gerade (E)`, `ungerade (O)` |
| Stoppbits | `1` | Auswahl: `1`, `2` |
| Unit-ID / Slave-ID | `1` |  |
| Gerätevorlage | `keine` | Mit Vorlage listet 'Variablen suchen' die passenden Register zum Übernehmen · Auswahl: `keine`, `SMA Wechselrichter (Unit-ID 3)`, `Fronius (SunSpec Float)`, `SolarEdge / SunSpec Int+SF`, `Fronius Smart Meter (über Wechselrichter, Unit-ID 200)`, `Eastron SDM630/SDM120/SDM72 Zähler`, `KEBA P30 x-Serie / P40 Wallbox (Unit-ID 255)`, `Alfen Eve Wallbox (Unit-ID 1)`, `Phoenix Contact / Wallbe Wallbox (Unit-ID 255)`, `Webasto Unite / Vestel EVC04 Wallbox (Unit-ID 255)`, `Webasto Next Wallbox (Unit-ID 255)`, `Mennekes AMTRON Compact 2.0s Wallbox (Unit-ID 50)`, `Huawei SUN2000 Wechselrichter (Unit-ID 1)`, `Kostal Plenticore Wechselrichter (Unit-ID 71, Port 1502)`, `Victron GX System (Unit-ID 100)`, `Sungrow SH Hybrid-Wechselrichter (Unit-ID 1)`, `SolaX X1/X3 Hybrid G3/G4 (Unit-ID 1)`, `GoodWe ET/EH/BT/BH Hybrid (Unit-ID 247)`, `Growatt Wechselrichter (Protokoll V1.24, Unit-ID 1)`, `Lambda Wärmepumpe EU-L (Unit-ID 1)`, `iDM Wärmepumpe Navigator 2.0 (Unit-ID 1)`, `Stiebel Eltron Wärmepumpe WPM über ISG (Unit-ID 1)`, `Nibe Wärmepumpe S-Serie (Unit-ID 1)`, `Siemens SENTRON PAC2200 / PAC2200CLP`, `Siemens SENTRON PAC3200 / PAC3200T`, `Siemens SENTRON PAC3120 / PAC3220`, `Siemens SENTRON PAC4200`, `Siemens SENTRON PAC4220`, `Siemens SENTRON PAC5100 / PAC5200`, `Siemens SENTRON PAC3100 (RS485)`, `Siemens SENTRON PAC1020 (RS485)`, `Siemens SENTRON PAC1600 7KT1651/7KT1652 (RS485)`, `Siemens SENTRON PAC1600 7KT1661/7KT1662 (RS485)`, `Siemens SENTRON PAC1600 7KT1665/7KT1666 (RS485)` |
| Byte-/Wortreihenfolge | `ABCD (Big Endian)` | Für 32/64-Bit-Werte. Meist ABCD, manche Geräte CDAB. · Auswahl: `ABCD (Big Endian)`, `CDAB (Word Swap)`, `BADC (Byte Swap)`, `DCBA (Little Endian)` |
| Adressierung | `0-basiert` | 1-basiert: Adresse 1 im Handbuch = Register 0 im Protokoll · Auswahl: `0-basiert`, `1-basiert` |
| Timeout (s) | `1` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Registertyp | `Holding Register (FC3)` | Auswahl: `Holding Register (FC3)`, `Input Register (FC4)`, `Coil (FC1)`, `Diskreter Eingang (FC2)` |
| Adresse (Pflichtfeld) |  | Registernummer laut Handbuch |
| Datentyp | `UINT16` | Auswahl: `INT16`, `UINT16`, `INT32`, `UINT32`, `FLOAT32`, `INT64`, `UINT64`, `FLOAT64`, `BOOL`, `STRING` |
| Bit (nur BOOL aus Register) |  | 0–15, leer = Bit 0 |
| Länge (Register, nur STRING) | `8` |  |
| Reihenfolge abweichend | `wie Verbindung` | Auswahl: `wie Verbindung`, `ABCD (Big Endian)`, `CDAB (Word Swap)`, `BADC (Byte Swap)`, `DCBA (Little Endian)` |
| Unit-ID abweichend |  | Leer = wie Verbindung |
| Skalierungsregister (SunSpec) |  | Adresse eines INT16-Skalierungsfaktors: Wert = Rohwert × 10^SF. Leer = keiner |
| Ungültiger Rohwert |  | z. B. 0x8000 oder 0xFFFFFFFF: dieser Wert wird nicht geschrieben |
<!-- /AUTO -->

## Fehlerbehebung

| Meldung / Verhalten | Ursache und Lösung |
|---|---|
| Illegal data address | Adresse um 1 verschoben → Adressierung 0-/1-basiert wechseln, Registertyp prüfen. |
| Werte unsinnig groß/klein | Byte-/Wortreihenfolge (ABCD ↔ CDAB) oder Datentyp falsch. |
| Timeout | IP/Port/Unit-ID prüfen, Modbus im Gerät aktiviert? Nur ein Client erlaubt (z. B. evcc liest schon)? |
| RTU: keine Antwort | Baudrate/Parität/Stoppbits, A/B vertauscht, Abschlusswiderstand. |
