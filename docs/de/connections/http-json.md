# HTTP/REST (JSON)

Universeller Adapter für alles, was Werte als JSON über HTTP liefert (Wechselrichter-APIs, Wallboxen, eigene Skripte).

* **Basis-URL**, z. B. `http://192.168.178.30/api/v1/data`; Methode GET oder POST (mit Body); Anmeldung keine/Basic/Digest/Bearer-Token; zusätzliche Header (z. B. `X-Api-Key: …`; Werte werden nach dem Speichern als `********` angezeigt und bleiben erhalten, solange die Zeile unverändert bleibt – ändert sich die Adresse, neu eingeben).
* Pro Variable: optionaler **Pfad** (wird an die Basis-URL angehängt oder ist eine eigene volle URL; Anmeldung, zusätzliche Header, Methode und Body gelten nur für den Host der Basis-URL – eine volle URL auf einen anderen Host wird ohne Anmeldung per GET abgefragt) und **JSON-Pfad** wie `data.power` oder `sensors[0].value`. Liefert die URL nur eine Zahl, JSON-Pfad leer lassen.
* Jede verschiedene URL wird pro Zyklus nur einmal abgerufen. **Variablen suchen** listet alle Werte der Basis-URL.
* HTTPS-Zertifikate werden geprüft; abschaltbar mit *TLS-Zertifikat prüfen: nein* (nur im eigenen Netz).
* Die Header `X-Forwarded-For`, `X-Forwarded-Proto` und `Forwarded` sind nicht erlaubt, die Verbindung meldet sonst einen Fehler.
* Eine Antwort darf entpackt höchstens 32 MB groß sein.

## Beispiel

Antwort von `http://192.168.178.30/api/status`:

```json
{"inverter": {"power": 2310, "temp": 41.5}, "strings": [{"u": 380.2}, {"u": 376.9}]}
```

Variablen: `inverter.power`, `inverter.temp`, `strings[0].u`, `strings[1].u`.

## Einstellungen

<!-- AUTO:conn:http_json -->
**HTTP/REST (JSON)** – Universeller Adapter: ruft eine URL ab und liest Werte per JSON-Pfad. Pro Zyklus wird jede verschiedene URL nur einmal abgefragt.

**Variablen suchen** wird unterstützt.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| Basis-URL (Pflichtfeld) |  | z. B. http://192.168.178.30/api/v1/data |
| Methode | `GET` | Auswahl: `GET`, `POST` |
| Body (bei POST) |  |  |
| Anmeldung | `keine` | Auswahl: `keine`, `Basic`, `Digest`, `Bearer-Token` |
| Benutzer |  |  |
| Passwort |  | 🔒 wird nie angezeigt oder exportiert |
| Token |  | 🔒 wird nie angezeigt oder exportiert |
| Zusätzliche Header |  | Eine Zeile pro Header, z. B. X-Api-Key: abc |
| TLS-Zertifikat prüfen | `ja` | Auswahl: `ja`, `nein` |
| Timeout (s) | `5` |  |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Pfad (optional) |  | Wird an die Basis-URL angehängt, z. B. /status. Leer = Basis-URL |
| JSON-Pfad |  | z. B. data.power oder sensors[0].value. Leer = ganze Antwort |
| Datentyp | `auto` | Auswahl: `auto`, `zahl`, `bool`, `text` |
<!-- /AUTO -->
