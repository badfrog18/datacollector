# EtherNet/IP (CIP)

EtherNet/IP über TCP 44818 mit der Bibliothek pycomm3. Die **Steuerung** wählt die Art des Zugriffs:

| Steuerung | Variablen | Teststand |
|---|---|---|
| **Allen-Bradley Logix / Micro800** (ControlLogix, CompactLogix, GuardLogix, Micro800) | symbolische Tags inkl. Strukturen (`Motor.Status`), Arrays (`Werte[3]`) und Programm-Tags (`Program:Main.Zaehler`); **Variablen suchen** liest die Tag-Liste | 📄 |
| **Omron NJ/NX** | globale Variablen, die in Sysmac Studio als **Netzwerkvariable** veröffentlicht sind (Read Tag, Datentyp aus der Antwort) | 🧪 |
| **Generisch** | CIP-Objekt-Attribute beliebiger EtherNet/IP-Geräte (Antriebe, Gateways, E/A-Knoten) als `@Klasse/Instanz/Attribut`, z. B. `@1/1/7` (Produktname) | 🧪 |

Teststand siehe [Geräteliste](https://github.com/badfrog18/datacollector/blob/main/GERAETE.md).

## Hinweise

* **Route/Slot:** bei ControlLogix-Racks den Slot der CPU angeben (z. B. `1`, leer = 0) oder eine CIP-Route. CompactLogix, Micro800 und Omron: leer lassen.
* **Datentyp** `auto` nimmt den Typ aus der Antwort; bei *Generisch* den Typ angeben, wenn das Attribut Rohbytes liefert.
* Strukturen werden wie bei S7 in einzelne Felder zerlegt.
* Verbindungsabbruch führt zu einer Neuverbindung; ein falscher Tag nur zu einem Fehler an dieser Variable.
* Es wird nie auf die Steuerung geschrieben.

<!-- AUTO:conn:enip -->
**EtherNet/IP (CIP)** – EtherNet/IP für Allen-Bradley ControlLogix/CompactLogix/Micro800 (symbolische Tags, Tag-Liste durchsuchen), Omron NJ/NX (veröffentlichte Netzwerkvariablen) und CIP-Objekt-Attribute beliebiger EtherNet/IP-Geräte.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| IP-Adresse (Pflichtfeld) |  |  |
| Steuerung | `Allen-Bradley Logix / Micro800` | Logix: Tag-Liste wird beim Verbinden geladen. Omron: nur Variablen, die in Sysmac Studio als Netzwerkvariable (Veröffentlichen: Eingang/Ausgang) markiert sind. Generisch: @Klasse/Instanz/Attribut. · Auswahl: `Allen-Bradley Logix / Micro800`, `Omron NJ/NX`, `Generisch (CIP-Objekte)` |
| Slot bzw. CIP-Route (optional) |  | ControlLogix: Slot der CPU, z. B. 1 (leer = 0). Komplexe Route z. B. backplane/2/enet/10.0.0.5/backplane/0. CompactLogix, Micro800, Omron: leer lassen. |
| Port | `44818` |  |
| Programm-Tags laden (Logix) | `True` | Aus: nur Controller-Tags, schnellerer Verbindungsaufbau bei sehr vielen Programm-Tags |
| Timeout (s) | `5` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Tag / Adresse (Pflichtfeld) |  | Logix: Motor.Speed, Program:Main.Zaehler, Werte[3], Status.5 (Bit). Omron: Variablenname. Alle: @Klasse/Instanz/Attribut, z. B. @1/1/7 (Produktname) |
| Datentyp | `auto` | auto: Logix und Omron liefern den Typ selbst. Für @Klasse/Instanz/Attribut angeben (auto = Zahl bis 8 Byte). · Auswahl: `auto`, `BOOL`, `SINT`, `INT`, `DINT`, `LINT`, `USINT`, `UINT`, `UDINT`, `ULINT`, `REAL`, `LREAL`, `STRING`, `SHORT_STRING` |
<!-- /AUTO -->

## Fehlerbehebung

| Meldung | Ursache |
|---|---|
| Connection refused / Zeitüberschreitung | Port 44818 nicht erreichbar, falsche IP, Firewall |
| Tag nicht gefunden | Name falsch, Programm-Tag ohne `Program:<Name>.` oder (Omron) Variable nicht als Netzwerkvariable veröffentlicht |
| Path destination unknown | falscher Slot bzw. falsche Route |
