# Monitoring — admin console + observability

## Architecture

```
kickoff ──► OTel spans ──► OTLP/HTTP endpoint (Jaeger | Langfuse | Datadog | Grafana)
       └─► crewai_event_bus ──► foundation.events (SQLite) ──► admin console
                                   └─► structlog JSON (stdout → cloud log drain)
```

- **Traces** come from OpenTelemetry (CrewAI emits lifecycle spans; our
  `kickoff_span` adds the parent). Endpoint is pure config:
  `AF_OTEL_EXPORTER_OTLP_ENDPOINT`. Swap backends with one env var.
- **Control data** (runs, tool failures, approvals) lands in SQLite via
  `foundation/events.py`, captured from `crewai_event_bus` (`ToolFailureDetectedEvent`).
- **Logs** are structlog JSON with `run_id` + `trace_id` on every line —
  correlate a log line to its exact span.

## Admin console (`uv run foundation serve-admin`)

| View | What it shows | Actions |
| --- | --- | --- |
| Runs | history, status, output, token usage | kill (cancel-flag), drill-in |
| Tool failures | tool, code, reason, policy, message | — |
| Approvals | pending HITL requests | approve / reject with note |

Auth: the API binds to `AF_ADMIN_HOST` (loopback by default). For cloud
deployment, terminate auth at a reverse proxy (SSO/OIDC) in front of `/admin`.

## Cloud deployment

1. `docker compose build` — image defaults to the admin console.
2. Set `AF_LOG_JSON=true` → JSON logs for your log drain.
3. Point `AF_OTEL_EXPORTER_OTLP_ENDPOINT` at your APM.
4. Mount `./data` (SQLite) on persistent storage, or fork
   `foundation.events.EventRecorder` to a Postgres backend (interface is small
   and self-contained by design).
5. Health check: `GET /api/health`.

## Self-hosted Langfuse (optional, richer LLM analytics)

Langfuse v3 needs ClickHouse/Redis/MinIO — use their official compose:
`https://langfuse.com/self-hosting`. Then set:

```
AF_OTEL_EXPORTER_OTLP_ENDPOINT=http://<langfuse-host>/api/public/otel/v1/traces
```

No code change. (CrewAI's managed alternative is CrewAI AMP — `tracing=True`
plus `crewai login` — but the foundation stays vendor-neutral by default.)

## What must never be silent

- Tool failures → `tool_failures` table + `tool_failure_recorded` error log
- Run start/finish → `runs` table + `run_started`/`run_finished` logs
- Approval requests → `approvals` table + warning log (visible in console)
- Config/wiring problems → `foundation validate` blocks the kickoff entirely
