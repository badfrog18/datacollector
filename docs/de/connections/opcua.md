# OPC UA

* **Endpoint-URL**, z. B. `opc.tcp://192.168.178.20:4840`.
* Variablen per **NodeId**, z. B. `ns=3;s="DB_Daten"."Leistung"` (Siemens) oder `ns=2;i=1001`.
* **Variablen suchen** durchsucht den Adressraum ab dem Objects-Ordner (oder ab „Suchen ab NodeId“, max. 3000 Variablen).
* **Security:** `None` oder `Basic256Sha256` / `Aes128_Sha256_RsaOaep` / `Aes256_Sha256_RsaPss` mit *Sign* bzw. *SignAndEncrypt*; Benutzer/Passwort oder anonym.
* Bei Security ≠ None erzeugt der Collector ein eigenes Client-Zertifikat (`/data/opcua/client_cert.der`). Viele Server (S7-1500, KEPServer) lehnen es beim ersten Mal ab – dann im Server unter „abgelehnte Zertifikate“ als vertrauenswürdig markieren.
* **Server-Zertifikat** (nur bei Security ≠ None): wird beim ersten Verbinden gemerkt und muss danach gleich bleiben. Zeigt der Server ein anderes, verbindet der Collector nicht und nennt den neuen Fingerprint; war der Wechsel gewollt, diesen ins Feld *Zertifikat-Fingerprint* eintragen.
* Alle Werte einer Verbindung werden in einer Anfrage gelesen; fehlerhafte Knoten (z. B. `BadNodeIdUnknown`) blockieren die anderen nicht.

## Einstellungen

<!-- AUTO:conn:opcua -->
**OPC UA** – OPC-UA-Server, z. B. S7-1500/1200 (FW ≥ 4.4), WinCC, KEPServer, Beckhoff, B&R. Variablen per NodeId, 'Variablen suchen' durchsucht den Adressraum.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| Endpoint-URL (Pflichtfeld) |  | z. B. opc.tcp://192.168.178.20:4840 |
| Security-Policy | `None` | Auswahl: `None`, `Basic256Sha256`, `Aes128_Sha256_RsaOaep`, `Aes256_Sha256_RsaPss` |
| Security-Modus | `SignAndEncrypt` | Nur bei Policy ≠ None. Client-Zertifikat wird automatisch erzeugt. · Auswahl: `Sign`, `SignAndEncrypt` |
| Zertifikat-Fingerprint (SHA-256) |  | Optional, nur bei Policy ≠ None. Leer = das Zertifikat des Servers wird beim ersten Verbinden gemerkt, danach muss es gleich bleiben. |
| Benutzer |  | Leer = anonym |
| Passwort |  | 🔒 wird nie angezeigt oder exportiert |
| Suchen ab NodeId |  | Leer = Objects-Ordner. z. B. ns=3;s=DataBlocksGlobal |
| Timeout (s) | `5` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| NodeId (Pflichtfeld) |  | z. B. ns=3;s="DB_Daten"."Leistung" oder ns=2;i=1001 |
<!-- /AUTO -->

## Fehlerbehebung

| Meldung / Verhalten | Ursache und Lösung |
|---|---|
| BadSecurityChecksFailed / BadCertificateUntrusted | Client-Zertifikat im Server vertrauen. |
| BadNodeIdUnknown | NodeId falsch (Namespace-Index `ns=` prüfen). |
| BadUserAccessDenied | Benutzer/Passwort oder Rechte im Server. |
