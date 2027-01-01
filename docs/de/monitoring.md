# Health-Check und Prometheus

Für Docker/Unraid, Uptime Kuma, Prometheus oder Grafana Agent.

## `/health`

`GET /health` liefert ohne Anmeldung den Gesamtzustand `ok`, `degraded` oder `fail` (HTTP 503 bei `fail`):

| Zustand | Wann |
|---|---|
| `fail` (Teil) | laufende Verbindung mit Verbindungs-/Lesefehler oder [hängendem](diagnostics.md#hangende-verbindungen-und-datenbanken) Lesen, aktive Datenbank mit Schreibfehler oder hängendem Schreiben |
| `degraded` | Variablen mit Fehler, Puffer ab 80 %, weniger als 200 MB frei |
| `fail` (gesamt) | alle aktiven Datenbanken oder alle laufenden Verbindungen ausgefallen |

Gestoppte Verbindungen und deaktivierte Datenbanken zählen nicht.

* `GET /health?details=1` – Zustand je Verbindung und Datenbank.
* `GET /metrics` – Prometheus-Textformat: Zustand, Lesedauer (letzte/Ø/max), Zyklen, Neuverbindungen, Variablen mit Fehler, geschrieben/verworfen, Puffer, Schreib- und Eingangsrate, Datenbankgröße/-grenze/Schreiblast (`datacollector_target_size_bytes`, `_size_limit_bytes`, `_busy_ratio`, `_write_duration_seconds`, `datacollector_target_buffer_limit_bytes`), letztes Schreiben, Laufzeit, freier Speicher.

Details und Metriken enthalten nur Namen, Typ und Zustand – keine Adressen, Fehlertexte oder Zugangsdaten.

## Zugriff

Reiter **Diagnose → Überwachung (Health-Check und Prometheus)** (nur Admin):

* **Nur mit Token** (Standard): `Authorization: Bearer <token>`. Token dort erzeugen (wird nur einmal angezeigt, gespeichert wird nur der Hash) oder per Umgebungsvariable `MONITORING_TOKEN` setzen. Angemeldete Admins/Bearbeiter und [API-Tokens](api.md) von Admins/Bearbeitern gehen ebenfalls.
* **Offen**: Details und Metriken ohne Anmeldung (nur im eigenen Netz sinnvoll).
* Falsche Tokens sperren die IP nach 5 Versuchen für 5 min.

Beispiel Prometheus:

```yaml
scrape_configs:
  - job_name: datacollector
    metrics_path: /metrics
    authorization:
      credentials: <token>
    static_configs:
      - targets: ["192.168.178.60:8090"]
```

Uptime Kuma: Monitor-Typ *HTTP(s)*, URL `http://<server>:8090/health` – bei `fail` antwortet der Collector mit 503 und der Monitor geht auf *down*. Wer schon bei `degraded` gewarnt werden will: Typ *HTTP(s) – Keyword* mit Keyword `"status":"ok"`.

## Docker-HEALTHCHECK

Der Docker-`HEALTHCHECK` ist ein Lebenszeichen: Der Container gilt als gesund, solange die Weboberfläche antwortet – auch bei `fail`, weil ein Neustart z. B. bei nicht erreichbarer Datenbank nicht hilft. Mit `HEALTHCHECK_STRICT=1` meldet Docker bei `fail` *unhealthy*.
