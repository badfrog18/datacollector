# SNMP

Echt getestet mit UniFi UDM Pro SE.

* v1, v2c (Community) und v3 (Benutzer, SHA/SHA-256/SHA-512/MD5, AES/DES).
* Variable = **OID**, nur als Zahlen (Namen wie `sysUpTime.0` werden abgelehnt), z. B. `1.3.6.1.2.1.1.3.0` (Laufzeit), `1.3.6.1.2.1.2.2.1.10.1` (empfangene Bytes Port 1), USV: `1.3.6.1.2.1.33.1.2.4.0` (Akkuladung %).
* **Variablen suchen** („Erkannte Messwerte“) zeigt nur brauchbare Werte, nach Gruppen:
  * **System:** Laufzeit, Name; bei Linux-Geräten (UniFi, NAS, Pi) Systemlast, CPU-Leerlauf, RAM.
  * **Ports** mit Namen (z. B. „eth8 (WAN)“), verbundene zuerst: Empfangen/Gesendet als **Datenrate in bit/s**, Status, Geschwindigkeit, Fehler.
  * **CPU, Speicher, Datenträger**, **Temperaturen**, **USV** (Ladung, Restlaufzeit, Last), **Synology**.
  * „Alle OIDs ab Start-OID“ listet den rohen Baum (max. 3000).
* **Auswertung „Änderung pro Sekunde“** macht aus einem Zähler eine Rate (Bytes/s; mit Faktor 8 Bit/s). Überlauf wird ausgeglichen, nach einem Geräteneustart wird ein Wert ausgelassen.

**Was bringt das?** Internet-Auslastung über den Tag, Ausfälle von Ports, Temperatur und Last von NAS und Router, Akkuzustand der USV – alles im selben Verlauf wie die Energiedaten und mit [Benachrichtigung](../notifications.md) bei Störung.

## Einstellungen

<!-- AUTO:conn:snmp -->
**SNMP** – SNMP v1/v2c/v3 – z. B. USV (Akkustand, Last), Switches (Traffic-Zähler), NAS, Drucker. Variablen suchen durchläuft den OID-Baum ab der Start-OID.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| IP-Adresse (Pflichtfeld) |  |  |
| Port | `161` |  |
| Version | `v2c` | Auswahl: `v1`, `v2c`, `v3` |
| Community (v1/v2c) | `public` | 🔒 wird nie angezeigt oder exportiert |
| Benutzer (v3) |  |  |
| Authentifizierung (v3) | `SHA` | Auswahl: `keine`, `MD5`, `SHA`, `SHA-256`, `SHA-512` |
| Auth-Passwort (v3) |  | 🔒 wird nie angezeigt oder exportiert |
| Verschlüsselung (v3) | `AES-128` | Auswahl: `keine`, `DES`, `AES-128`, `AES-256` |
| Priv-Passwort (v3) |  | 🔒 wird nie angezeigt oder exportiert |
| Suchen | `Erkannte Messwerte (empfohlen)` | Empfohlen: erkennt Ports (mit Namen), Datenraten, CPU, RAM, Speicher, Temperaturen, USV-Werte. 'Alle OIDs' listet den OID-Baum ab der Start-OID (ohne Routing-/ARP-/Verbindungstabellen). · Auswahl: `Erkannte Messwerte (empfohlen)`, `Alle OIDs ab Start-OID` |
| Start-OID (nur 'Alle OIDs') | `1.3.6.1.2.1` | 1.3.6.1.2.1 = Standard-MIB, 1.3.6.1.4.1 = Herstellerbereich, 1.3.6.1.2.1.33 = USV-MIB |
| Timeout (s) | `2` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| OID (Pflichtfeld) |  | z. B. 1.3.6.1.2.1.1.3.0 (Laufzeit) oder 1.3.6.1.2.1.2.2.1.10.1 (ifInOctets Port 1) |
| Datentyp | `auto` | Auswahl: `auto`, `zahl`, `text` |
| Auswertung | `Wert` | 'Änderung pro Sekunde' für Zähler (z. B. ifHCInOctets): ergibt Bytes/s, mit Faktor 8 Bit/s. Zählerüberlauf und Neustart des Geräts werden erkannt. · Auswahl: `Wert`, `Änderung pro Sekunde` |
<!-- /AUTO -->

## Fehlerbehebung

| Meldung / Verhalten | Ursache und Lösung |
|---|---|
| Timeout | SNMP im Gerät nicht aktiv, Community/Benutzer falsch oder Firewall (UDP 161). |
| noSuchObject | OID gibt es auf dem Gerät nicht → *Variablen suchen*. |
| Rate springt nach Neustart | normal: ein Wert wird ausgelassen, danach stimmt es wieder. |
