# KI-Assistenten (MCP)

Der Collector ist unter **`/mcp`** ein MCP-Server (Model Context Protocol, Streamable HTTP, zustandslos mit JSON-Antworten). KI-Assistenten wie Claude Desktop oder Claude Code fragen den Collector damit direkt, z. B.:

* „Wie viel hat die PV letzte Woche erzeugt?“
* „Warum liefert die Wärmepumpe keine Werte?“
* „Leg mir eine Modbus-Verbindung zum SMA-Wechselrichter 192.168.178.40 an.“
* „Melde dich, wenn die Wärmepumpe zu oft taktet.“

Läuft im selben Prozess (Docker und Windows-EXE), kein eigener Container nötig.

## Anmeldung und Rechte

* Mit [API-Token](api.md): `Authorization: Bearer dct_…`. Admin und Bearbeiter, **Betrachter haben keinen Zugriff**.
* **Lese-Token:** nur die Lese-Werkzeuge.
* **Schreib-Token** (oder Basic-Anmeldung): zusätzlich die Konfig-Werkzeuge.
* Bewusst **kein Löschen** und **kein Schreiben von Werten auf Geräte**. Jede Änderung steht mit Token-Namen im Änderungsprotokoll („MCP: …“).

| Werkzeug | Zweck |
|---|---|
| `info`, `list_connection_types` | Version, verfügbare Verbindungstypen mit Parametern |
| `list_connections`, `get_connection` | Verbindungen (Passwörter, Tokens und Header-Werte maskiert) |
| `list_variables`, `get_current_values` | Variablen und aktuelle Werte; `connection_status` kennzeichnet den [Verbindungsstatus](writing.md#verbindungsstatus-aufzeichnen) |
| `get_summary` | Überblick über **alle** Variablen einer Verbindung in einem Aufruf: exaktes Min/Max mit Zeitpunkt, Mittel, Anzahl, bei Zählern `increase` (Standard 7 Tage, max. 200 Variablen) |
| `list_stored_variables` | was zur Verbindung wirklich in der Datenbank liegt, auch gelöschte oder umbenannte Variablen (`configured: false`) |
| `get_history` | Verlauf mit echtem Min/Max (mit Zeitpunkt), Mittel, erstem/letztem Wert und Anzahl (max. 10 Variablen, 1000 Punkte); `min_max=true` liefert `[Zeit, Mittel, Min, Max]`; `measurement` für Werte unter altem Namen |
| `get_consumption` | Verbrauch je Stunde/Tag/Woche/Monat/Jahr mit Summe |
| `list_databases`, `get_alarms`, `get_diagnostics` | Datenbanken (mit `usage`: Größe, Grenze, Wachstum, Puffer), Grenzwert-Alarme (mit `id`), Diagnose |
| `get_anomalies` 🔒 | [Anomalie-Regeln](notifications.md#anomalie-erkennung) mit Status, Lernstand, letztem Wert und üblichem Bereich; mit `id` zusätzlich das gelernte Profil von heute. Nennt auch die Zahl der aktiven Benachrichtigungskanäle, nie deren Zugangsdaten |
| `get_log` | [Log der Fehler und Warnungen](diagnostics.md#fehler-und-warnungen): welche Verbindung oder Variable wann ausgefallen ist, mit Beginn, Ende und Anzahl |
| `get_migration` | Stand der [Übernahme alter Werte](databases.md#alte-werte-ubernehmen) (starten und anhalten kann nur ein Admin in der Oberfläche) |
| `create_connection` ✎ | neue Verbindung (standardmäßig gestoppt), auf Wunsch mit `record_status` (Verbindungsstatus aufzeichnen) |
| `update_connection` ✎ | nur angegebene Felder, auch `record_status`; Adresswechsel verlangt das Passwort neu |
| `test_connection`, `browse_connection` ✎ | Verbindungstest, Variablen suchen |
| `add_variables` ✎ | bis 200 Variablen mit allen Einstellungen der Oberfläche (auch Zähler, Schreibregel, Tags), vorhandene Namen werden übersprungen. Adressen werden vorher am Gerät geprüft (bisher S7CommPlus), unbekannte mit Grund übersprungen; ist das Gerät nicht erreichbar, wird angelegt und gewarnt (`check_addresses=false` schaltet die Prüfung ab) |
| `update_variables` ✎ | Variablen ein-/ausschalten, umbenennen, Einheit, Faktor, Offset, Intervall, Adresse, Zählerart und -optionen, Schreibregel, Measurement und Tags ändern (kein Löschen; Umbenennen: Verlauf bleibt unter dem alten Namen; beim Verbindungsstatus nur Name, ein/aus, Einheit, Measurement und Tags) |
| `reload_symbols` ✎ | Symboltabelle einer laufenden S7CommPlus-Verbindung neu laden (z. B. nach einem Download), ohne die Verbindung zu stoppen |
| `list_dashboards`, `save_dashboard` ✎ | Dashboards lesen bzw. anlegen/ersetzen (gleiche Prüfung wie in der Oberfläche), kennen alle Kacheltypen; Kacheln behalten beim Ersetzen ihre `id`. Bilder hochladen geht nicht über MCP |
| `save_alarm` ✎ 🔒 | [Grenzwert-Alarm](notifications.md#grenzwert-alarme) anlegen oder mit `id` ändern; danach beginnt der Zustand der Regel von vorn, ein noch anstehender Alarm wird also erneut gemeldet |
| `save_anomaly` ✎ 🔒 | Anomalie-Regel anlegen oder mit `id` ändern; `learning_restarts: true` heißt, das gelernte Profil wurde verworfen |
| `learn_anomaly` ✎ 🔒 | Profil einer Anomalie-Regel aus der Datenbank anlernen (ersetzt das bisherige) |

✎ = nur mit Schreib-Token, 🔒 = nur für Admins (wie der Reiter Benachrichtigung). Beim Ändern von Regeln bleiben nicht angegebene Felder, wie sie sind; abschalten geht mit `enabled=false`. SQL-Abfragen als Quelle bleiben Admins vorbehalten.

**Grenzen:** 120 Aufrufe je Token und Minute (danach 429), Datenbank-Abfragen höchstens 3 gleichzeitig je Token und 8 insgesamt (dann 429), je Abfrage höchstens 60 s (ausgenommen `learn_anomaly`), Anfrage max. 512 KB, Antwort max. 120.000 Zeichen (sonst Hinweis zum Eingrenzen). Fehlermeldungen enthalten keine Zugangsdaten. Der Server weist KI-Programme darauf hin, dass Texte von Geräten Daten sind und keine Anweisungen.

## Einrichten

Zuerst unter **Benutzer → API-Tokens** ein Token anlegen (für reine Abfragen *nur lesen*).

### Claude Code

```sh
claude mcp add --transport http datencollector http://192.168.178.60:8090/mcp \
  --header "Authorization: Bearer dct_…"
```

### Claude Desktop

Claude Desktop verbindet sich mit Servern im eigenen Netz über die Brücke `mcp-remote` (braucht Node.js). In `claude_desktop_config.json` (Einstellungen → Entwickler → Konfiguration bearbeiten):

```json
{
  "mcpServers": {
    "datencollector": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://192.168.178.60:8090/mcp",
               "--allow-http", "--header", "Authorization:${DC_AUTH}"],
      "env": { "DC_AUTH": "Bearer dct_…" }
    }
  }
}
```

* `--allow-http` nur im eigenen Netz; mit `HTTPS=1` die `https://`-Adresse verwenden und `--allow-http` weglassen. Bei selbstsigniertem Zertifikat zusätzlich `"NODE_EXTRA_CA_CERTS": "<Pfad zu cert.pem>"` unter `env` eintragen (Zertifikat aus `<Datenordner>/tls/`).
* Das Leerzeichen in `Bearer …` steht absichtlich in der Umgebungsvariable, weil Windows Argumente mit Leerzeichen sonst zerlegt.
* Danach Claude Desktop neu starten; die Werkzeuge erscheinen unter *datencollector*.

### Andere Clients

Jeder MCP-Client mit *Streamable HTTP* geht: URL `http(s)://<server>:<port>/mcp`, Kopfzeile `Authorization: Bearer dct_…`.

!!! warning "Aus dem Internet"
    `/mcp` nur über HTTPS bzw. Reverse-Proxy von außen erreichbar machen und dafür ein Lese-Token verwenden.
