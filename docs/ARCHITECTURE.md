# Architecture

## Module map

```
src/foundation/            The framework layer (no application logic)
├── settings.py            All tunables; AF_* env; cached Settings()
├── logging.py             structlog config; run_id/trace_id on every line;
│                          routes CrewAI's internal logger through the same format
├── llm.py                 The only LLM constructor (provider routing, gateways)
├── state.py               Pydantic data contracts shared across crews/flows/admin
├── io/http.py             HTTP with settings-driven timeout/retry (the only client)
├── jsonc.py               JSONC parser for config files
├── events.py              SQLite store: runs, tool failures, events, approvals
├── event_bus.py           crewai_event_bus → store subscription (defensive imports)
├── control.py             Cancel flags (admin kill-switch ↔ flow cooperation)
├── tracing.py             OTel tracer provider + kickoff parent spans
├── validate.py            Fail-fast startup gate (see below)
└── cli.py                 foundation validate|run-crew|run-flow|healthcheck-mcp|serve-admin

tools/     Custom tools; registry maps "custom:<name>" → factory
mcp/       Catalog config + selection guide
crews/     JSON-first crew definitions
flows/     Flow classes composing crews + bare LLM steps
admin/     FastAPI console reading the same SQLite store
```

## Data flow (in/out at every boundary)

```
operator/CLI/webhook
   │ inputs (dict → crew {placeholder} slots / Flow state fields)
   ▼
validate.py ── fail fast: env keys, configs, tool refs, MCP, storage
   ▼
CLI bootstrap: configure_logging → export_crewai_env → attach_event_recorder → setup_tracing → new_run_id
   ▼
kickoff (span parent opened)
   ├─ Crew: agents use tools (args_schema validated → Pydantic result / ToolFailure
   │        → event bus → store) and return TaskOutput (raw + pydantic + tool_failures)
   └─ Flow: Pydantic state mutated by steps; @persist snapshots to SQLite;
            @router branches on state; ensure_not_cancelled() between steps
   ▼
recorder.finish_run(status, output, token_usage)  →  admin console / logs / traces
```

## Invariants

1. **One LLM constructor.** `build_llm()` is the only place `crewai.LLM` is
   built; provider switching is data, not code.
2. **One HTTP client.** All outbound HTTP goes through `foundation.io.http`
   (timeout + retries from settings). Tools never import httpx directly.
3. **Tools are data.** Configs reference `custom:<name>`; the registry resolves;
   `validate.py` fails the run if any reference is missing or any registration
   is unused.
4. **Nothing silent.** Failures are one of: raised (fail-fast), returned as
   `ToolFailure` (recorded + event), or logged with context. There is no fourth
   path.
5. **Cancel is cooperative.** Admin writes a flag file; flow steps check it
   between steps (`ensure_not_cancelled`), so kills never corrupt mid-step work.
6. **State is Pydantic.** Flow states and structured outputs are declared in
   `state.py`; new shapes belong there, not inline.

## Startup gate (validate.py)

| Check | Fails when |
| --- | --- |
| Required env keys | any name in `AF_REQUIRED_ENV_KEYS` unset |
| Provider key | model's provider env var unset (unless `AF_LLM_API_KEY`) |
| Crew configs | JSONC unparseable |
| Tool references | `custom:<name>` not registered, builtin not importable |
| Registry coverage | registered tool never referenced (dead code) |
| MCP servers | missing transport/command/url, HTTP endpoint unhealthy |
| Storage | data dir / DB path not writable |

## Admin console

Reads the SQLite store directly — no separate backend, no drift between what
runs produce and what the console shows. Endpoints: `GET /api/runs`,
`GET /api/runs/{id}`, `GET /api/failures`, `GET /api/approvals`,
`POST /api/approvals/{id}/decide`, `POST /api/runs/{id}/kill`,
`GET /api/health`. Auth is expected at the reverse proxy, not in the app.

## Extension points

- **New tool** → subclass in `tools/`, `register()`, reference from a config.
- **New crew** → copy `crews/_template_crew/`, keep name = folder name.
- **New flow** → copy `flows/_template_flow.py`; state model goes in `state.py`.
- **New MCP server** → add an entry to `mcp/servers.jsonc` (validated at startup).
- **Different trace backend** → change `AF_OTEL_EXPORTER_OTLP_ENDPOINT`. Done.
