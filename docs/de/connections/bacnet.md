# BACnet/IP

BACnet/IP für die Gebäudeleittechnik: Heizungs-, Lüftungs- und Klimaregler, Zähler, Gateways. Gelesen wird `present-value` oder eine andere Eigenschaft eines Objekts. Bibliothek: BACpypes3. Teststand 🧪 (gegen BACpypes3-Testgerät), siehe [Geräteliste](https://github.com/badfrog18/datacollector/blob/main/GERAETE.md).

## Objekte angeben

| Schreibweise | Bedeutung |
|---|---|
| `analog-input,1` | Objekttyp und Instanz |
| `AI1`, `AV:3`, `MSV7`, `BI2` | Kurzform (AI/AO/AV, BI/BO/BV, MSI/MSO/MSV …) |
| Eigenschaft `present-value` | Standard; andere z. B. `status-flags`, `units`, `priority-array` mit **Index** |

**Variablen suchen** liest die Objektliste des Geräts (auch bei Geräten ohne Segmentierung) mit Name, Beschreibung und Einheit; die Einheit wird beim Übernehmen vorbelegt.

## Hinweise

* Mehrere Werte werden gebündelt per **ReadPropertyMultiple** gelesen (Anzahl je Anfrage einstellbar). Lehnt das Gerät das ab, liest der Collector automatisch einzeln.
* **Geräte-Instanz** leer lassen: sie wird per Who-Is direkt an die IP ermittelt (Unicast, klappt auch im Docker-Bridge-Netz).
* Geräte hinter einem **BACnet-Router** (z. B. MS/TP) über *Netz:MAC hinter Router*, z. B. `2001:5` (MS/TP-Gerät 5 im Netz 2001).
* **Eigener UDP-Port** standardmäßig automatisch (0), damit mehrere BACnet-Verbindungen gleichzeitig laufen. Nur auf 47808 stellen, wenn das Gerät Antworten fest an diesen Port schickt; dann im Docker-Container Port `47808/udp` freigeben oder Netzwerktyp Host verwenden.
* Antwortet das Gerät nicht (Timeout je Anfrage), baut der Collector die Verbindung mit wachsender Pause neu auf.
* Es wird nie auf das Gerät geschrieben.

<!-- AUTO:conn:bacnet -->
**BACnet/IP** – BACnet/IP für Gebäudeleittechnik (Heizung, Lüftung, Klima, Zähler). Liest Present_Value oder andere Eigenschaften von Objekten wie analog-input,1; Variablen suchen liest die Objektliste des Geräts. Geräte hinter einem BACnet-Router (MS/TP) über Netz:MAC.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| IP-Adresse (Pflichtfeld) |  | IP des BACnet-Geräts bzw. des BACnet-Routers. Funktioniert auch im Docker-Bridge-Netz (Unicast). |
| Port | `47808` | Standard 47808 (0xBAC0) |
| Netz:MAC hinter Router (optional) |  | Nur für Geräte hinter einem BACnet-Router, z. B. MS/TP-Gerät 5 im Netz 2001: 2001:5 |
| Geräte-Instanz (optional) |  | Device-ID des Geräts. Leer = per Who-Is an die IP-Adresse ermitteln. |
| Werte je Anfrage | `20` | Mehrere Werte gebündelt lesen (ReadPropertyMultiple). 1 = einzeln. Kann das Gerät das nicht, wird automatisch einzeln gelesen. |
| Timeout (s) | `3` |  |
| Eigener UDP-Port | `0` | 0 = automatisch (empfohlen, mehrere Verbindungen möglich). 47808 nur, wenn das Gerät Antworten fest an Port 47808 schickt; dann nur eine BACnet-Verbindung je Collector. |
| Eigene IP (optional) |  | Nur bei mehreren Netzwerkkarten, z. B. 192.168.178.60/24. Leer = automatisch. |
| Eigene Geräte-Instanz | `4194302` | Device-ID des Collectors im BACnet-Netz. Muss im Netz eindeutig sein. |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Objekt (Pflichtfeld) |  | Objekttyp und Instanz, z. B. analog-input,1 oder kurz AI1, AV:3, BI 2, MSV7 |
| Eigenschaft | `present-value` | Standard present-value. Andere z. B. status-flags, out-of-service, priority-array, units |
| Array-Index (optional) |  | Nur für Array-Eigenschaften, z. B. 8 für priority-array Priorität 8 |
<!-- /AUTO -->

## Fehlerbehebung

| Meldung | Ursache |
|---|---|
| Zeitüberschreitung | Gerät antwortet nicht auf UDP 47808: IP, Firewall, VLAN prüfen; BBMD/Router-Einstellungen bei anderen Subnetzen |
| `unknown-object` | Objekt gibt es nicht: Variablen suchen verwenden |
| `unknown-property` | Eigenschaft gibt es bei diesem Objekt nicht |
| Segmentierung nicht unterstützt | wird automatisch berücksichtigt; ggf. *Werte je Anfrage* verkleinern |
