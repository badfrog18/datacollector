# REST-API und API-Tokens

Für Skripte, n8n, Node-RED, Home Assistant und eigene Auswertungen. Die stabile, **nur lesende** API liegt unter `/api/v1`; Felder werden dort nur ergänzt, nie umbenannt.

## API-Tokens

Reiter **Benutzer → API-Tokens** (nur Admin):

* Je Token: Name, **Benutzer**, Umfang **nur lesen** oder **lesen und ändern**, Ablauf 30/90/365 Tage oder unbegrenzt. Jederzeit widerrufbar; die Liste zeigt *zuletzt benutzt* mit IP.
* Das Token (`dct_…`, 256 bit) wird **nur einmal** angezeigt; gespeichert wird nur der SHA-256.
* Ein Token hat höchstens die Rechte seines Benutzers. Gesperrter oder gelöschter Benutzer = Token sofort ungültig. **Betrachter**-Tokens (für die [Android-App](android.md)) gelten wie deren Sitzung nur für freigegebene Dashboards und Ansichten, nicht für `/api/v1`.
* Anfrage mit `Authorization: Bearer dct_…`. Gilt auch für die interne API (`/api/…`), für [`/mcp`](mcp.md) und für [`/health?details=1` und `/metrics`](monitoring.md).
* Tokens von Domänenbenutzern (AD) gelten nicht mehr, sobald das Konto in der Domäne gesperrt oder entfernt wird ([Benutzer](users.md)).
* Mit Token **gesperrt**: Tokens und Benutzer verwalten, Domänen-Anmeldung, eigenes Passwort, Sicherungen herunterladen/hochladen/wiederherstellen/löschen und Sicherungs-Einstellungen.
* **Lese-Tokens** dürfen per POST nur Verlauf, Verbrauch, Ansichten, Dashboard-Verlaufslinien, Bericht erzeugen, Verdichtungs-Vorschau, Vorschau der Übernahme alter Werte (nur Admin) und `/mcp`. Tests, Durchsuchen und ETS-Import brauchen ein Schreib-Token.
* Änderungen per Token stehen mit Token-Namen im Änderungsprotokoll. Falsche Tokens sperren keine Adresse (ein Token ist zu lang zum Raten). Beim Wiederherstellen einer Sicherung bleiben inzwischen widerrufene Tokens ungültig.

HTTP-Basic (`-u benutzer:passwort`) für Skripte funktioniert weiter.

## Endpunkte `/api/v1`

| Endpunkt | Inhalt |
|---|---|
| `GET /api/v1/info` | Version, angemeldeter Benutzer, Token-Umfang |
| `GET /api/v1/connections` | Verbindungen mit Zustand; `record_status` = [Verbindungsstatus](writing.md#verbindungsstatus-aufzeichnen) wird aufgezeichnet |
| `GET /api/v1/variables?connection=…` | Variablen (alle oder einer Verbindung); `connection_status` = diese Variable ist der Verbindungsstatus |
| `GET /api/v1/values?connection=…&variable=…` | aktuelle Werte mit Einheit und Zeitstempel (`variable` wiederholbar) |
| `GET /api/v1/values/{id}` | aktueller Wert einer Variable |
| `GET /api/v1/alarms` | offene Grenzwert-Alarme, Anomalien und Störungen (Verbindung, Datenbank, Puffer, Datenbank fast voll, Sicherung) mit stabilem Schlüssel und Beginn; Fehlertexte maskiert |
| `GET /api/v1/targets` | Datenbanken (ohne Zugangsdaten), mit `usage`: Größe, Grenze, Wachstum, `buffer_mb`, `buffer_limit_mb`, `buffer_disk_limited` |
| `GET /api/v1/log` | [Log der Fehler und Warnungen](diagnostics.md#fehler-und-warnungen), neueste zuerst. Filter: `kind` (`connection`/`database`/`program`), `connection`, `variable`, `level` (`error`/`warning`/`info`), `search`, `start`, `end`, `active=true`, `limit` (Standard 100, max. 1000) |
| `GET /api/v1/migration` | Stand der [Übernahme alter Werte](databases.md#alte-werte-ubernehmen): `status`, `pct`, `source`, `target`, `position`, `written`, `existing`, `rejected`, `error` |
| `GET /api/v1/history?connection=…&variable=…&start=…&end=…&points=800` | Verlauf aus InfluxDB/SQL, Mittel je Raster (max. 20 Variablen) |
| `GET /api/v1/history?…&agg=minmax` | zusätzlich je Raster echtes Min/Max und Anzahl sowie `stats` über den ganzen Zeitraum; `measurement=` für Werte unter altem Measurement-Namen |
| `GET /api/v1/summary?connection=…&start=…&end=…` | alle Variablen einer Verbindung: Min/Max mit Zeitpunkt, Mittel, Anzahl, `increase` (Zähler), `on_change` (Standard 7 Tage, max. 200 Variablen) |
| `GET /api/v1/stored?connection=…` | Variablen, die zur Verbindung in der Datenbank liegen, auch gelöschte/umbenannte (`configured: false`) |
| `GET /api/v1/consumption?connection=…&variable=…&period=tag` | Verbrauch je `stunde`/`tag`/`woche`/`monat`/`jahr` aus Zählerständen (max. 8 Zähler) |

Datenbank-Abfragen (`history`, `summary`, `stored`, `consumption`): höchstens 120 je Token und Minute (danach 429), höchstens 3 gleichzeitig je Token und 8 gleichzeitig insgesamt (darüber Warten bis 20 s, dann 429 mit `Retry-After`); eine Abfrage darf höchstens 60 s dauern (danach 504). Alle Endpunkte lesen nur.

**Grenzen der Schnittstellen:** Anfragen höchstens 16 MB, von Betrachtern 1 MB, Datei-Uploads (Sicherung, Import, ETS) 70 MB; darüber 413. Je Sammelaufruf höchstens 20.000 Variablen und 10.000 Verbindungen (sonst 422), höchstens 1.000 gespeicherte Ansichten. Tests und Suchen: 8 gleichzeitig, 16 warten, danach 429 mit `Retry-After`.

Den Verbindungsstatus schalten Skripte mit Schreib-Token über das Feld `record_status` der internen Verbindungs-Endpunkte (`/api/connections`, auch im Sammelaufruf); ohne Angabe bleibt er unverändert.

Oberfläche (Dashboards, nicht unter `/api/v1`): `GET /api/changelog` liefert die Änderungen der laufenden Version (Bearbeiter und Admin), `POST /api/dashboards/images` lädt ein Anlagenbild hoch (Schreib-Token).

Ebenfalls außerhalb von `/api/v1`, für Skripte: `GET /api/log/export?format=xml|txt` (Admin und Bearbeiter), `GET /api/audit/export?format=xml|txt` und `GET`/`PUT /api/log/settings` (nur Admin; `PUT` mit Schreib-Token).

Verbindung als Name oder ID. Zeiten als Unix-Sekunden/-Millisekunden, ISO 8601 (ohne Zone = Ortszeit), `now` oder relativ (`-24h`, `-7d`). Ohne `target` nimmt `history`/`consumption` die erste Datenbank mit Verlauf dieser Verbindung.

Beispiel:

```sh
curl -H "Authorization: Bearer dct_…" \
  "http://192.168.178.60:8090/api/v1/values?connection=Fronius&variable=PAC"
```

**n8n:** Knoten *HTTP Request*, Authentication *Generic → Header Auth*, Name `Authorization`, Wert `Bearer dct_…`.

## OpenAPI-Doku

Unter **`/api-docs`** (Swagger UI, lokal ausgeliefert, nur angemeldet; `/docs` leitet dorthin) lassen sich alle Endpunkte ausprobieren. Das Schema liegt unter `/api/v1/openapi.json`, mit Beispielen für curl und n8n.

!!! tip "Aus dem Internet"
    Tokens nur über HTTPS schicken. Für Zugriff von außen einen Reverse-Proxy mit TLS davorschalten (siehe [Sicherheit](security.md)).
