# OPC UA

* **Endpoint URL**, e.g. `opc.tcp://192.168.178.20:4840`.
* Variables by **NodeId**, e.g. `ns=3;s="DB_Data"."Power"` (Siemens) or `ns=2;i=1001`.
* **Search variables** browses the address space from the Objects folder (or from "Search from NodeId", max. 3000 variables).
* **Security:** `None` or `Basic256Sha256` / `Aes128_Sha256_RsaOaep` / `Aes256_Sha256_RsaPss` with *Sign* or *SignAndEncrypt*; user/password or anonymous.
* With security ≠ None the collector creates its own client certificate (`/data/opcua/client_cert.der`). Many servers (S7-1500, KEPServer) reject it the first time – then mark it as trusted under "rejected certificates" on the server.
* **Server certificate** (only with security ≠ None): it is remembered on the first connection and must stay the same. If the server presents another one, the collector does not connect and shows the new fingerprint; if the change was intended, enter it in the *Certificate fingerprint* field.
* All values of a connection are read in one request; faulty nodes (e.g. `BadNodeIdUnknown`) do not block the others.

## Settings

<!-- AUTO:conn:opcua -->
**OPC UA** – OPC UA server, e.g. S7-1500/1200 (FW ≥ 4.4), WinCC, KEPServer, Beckhoff, B&R. Variables via NodeId, 'Search variables' browses the address space.

**Search variables** is supported.

*Connection settings*

| Field | Default | Notes |
|---|---|---|
| Endpoint URL (required) |  | e.g. opc.tcp://192.168.178.20:4840 |
| Security policy | `None` | Options: `None`, `Basic256Sha256`, `Aes128_Sha256_RsaOaep`, `Aes256_Sha256_RsaPss` |
| Security mode | `SignAndEncrypt` | Only with policy ≠ None. Client certificate is created automatically. · Options: `Sign`, `SignAndEncrypt` |
| Certificate fingerprint (SHA-256) |  | Optional, only with policy ≠ None. Empty = the server’s certificate is remembered on the first connection and must stay the same afterwards. |
| Users |  | Empty = anonymous |
| Password |  | 🔒 never shown or exported |
| Search from NodeId |  | Empty = Objects folder. e.g. ns=3;s=DataBlocksGlobal |
| Timeout (s) | `5` |  |

*Settings per variable*

| Field | Default | Notes |
|---|---|---|
| NodeId (required) |  | e.g. ns=3;s="DB_Daten"."Leistung" or ns=2;i=1001 |
<!-- /AUTO -->

## Troubleshooting

| Message / behaviour | Cause and fix |
|---|---|
| BadSecurityChecksFailed / BadCertificateUntrusted | Trust the client certificate on the server. |
| BadNodeIdUnknown | Wrong NodeId (check namespace index `ns=`). |
| BadUserAccessDenied | User/password or permissions on the server. |
