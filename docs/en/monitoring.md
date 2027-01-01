# Health check and Prometheus

For Docker/Unraid, Uptime Kuma, Prometheus or Grafana Agent.

## `/health`

`GET /health` returns the overall state `ok`, `degraded` or `fail` without login (HTTP 503 on `fail`):

| State | When |
|---|---|
| `fail` (part) | running connection with connection/read error or a [hanging](diagnostics.md#hanging-connections-and-databases) read, active database with write error or a hanging write |
| `degraded` | variables with errors, buffer at 80 % or more, less than 200 MB free |
| `fail` (overall) | all active databases or all running connections failed |

Stopped connections and disabled databases do not count.

* `GET /health?details=1` – state per connection and database.
* `GET /metrics` – Prometheus text format: state, read duration (last/avg/max), cycles, reconnects, variables with errors, written/dropped, buffer, write and input rate, database size/limit/write load (`datacollector_target_size_bytes`, `_size_limit_bytes`, `_busy_ratio`, `_write_duration_seconds`, `datacollector_target_buffer_limit_bytes`), last write, uptime, free disk space.

Details and metrics contain only names, type and state – no addresses, error texts or credentials.

## Access

Tab **Diagnostics → Monitoring (health check and Prometheus)** (admins only):

* **Token only** (default): `Authorization: Bearer <token>`. Create the token there (shown only once, only the hash is stored) or set it with the environment variable `MONITORING_TOKEN`. Logged-in admins/editors and [API tokens](api.md) of admins/editors work as well.
* **Open**: details and metrics without login (only sensible inside your own network).
* Wrong tokens lock the IP for 5 min after 5 attempts.

Prometheus example:

```yaml
scrape_configs:
  - job_name: datacollector
    metrics_path: /metrics
    authorization:
      credentials: <token>
    static_configs:
      - targets: ["192.168.178.60:8090"]
```

Uptime Kuma: monitor type *HTTP(s)*, URL `http://<server>:8090/health` – on `fail` the collector answers 503 and the monitor goes *down*. To be warned on `degraded` too: type *HTTP(s) – Keyword* with keyword `"status":"ok"`.

## Docker HEALTHCHECK

The Docker `HEALTHCHECK` is a liveness check: the container counts as healthy as long as the web interface answers – even on `fail`, because a restart does not help e.g. when the database is unreachable. With `HEALTHCHECK_STRICT=1` Docker reports *unhealthy* on `fail`.
