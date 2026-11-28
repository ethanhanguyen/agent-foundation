# Debugging

## Local debug mode (one env flip)

```bash
AF_LOG_LEVEL=DEBUG
AF_LOG_JSON=false
AF_OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318/v1/traces   # + docker compose up jaeger
```

Every agent step, tool call, and LLM interaction appears in the console and as
a span in the Jaeger UI (http://localhost:16686).

## Replay a failed/historic run

Flows with `@persist` snapshot their state to SQLite. Re-run (resume) or fork
from any state id without re-doing prior work:

```python
flow = TemplateFlow()
flow.kickoff(inputs={"id": "<state_uuid>"})              # resume same history
flow.kickoff(restore_from_state_id="<state_uuid>")       # fork to a new state id
```

Find state ids in the SQLite DB (`AF_DATABASE_PATH`). Use this to reproduce a
failure from the exact point it diverged.

## Log ↔ trace correlation

Every log line carries `run_id` (per kickoff) and `trace_id`/`span_id`
(when tracing is on). In Jaeger/Langfuse, copy the trace_id and grep the logs —
or the reverse. No other correlation tooling needed.

## Common failures and where they surface

| Symptom | First place to look |
| --- | --- |
| `foundation validate` exits 1 | The problems list it logs (env key, unreadable config, unresolved tool, unreachable MCP) |
| Run failed, no output | Admin → Runs → drill-in: `error` field + tool failures for that run |
| Agent keeps calling the same tool | Repeated-call guard logs; check `tool_failures` reason `REPEATED_CALL` |
| Tool result looks like an error string | A tool returning text instead of `ToolFailure` — fix the tool (see `tools/template.py`) |
| CrewAI logs spam or duplicate | Logging is routed centrally; never attach your own handler to the `crewai` logger |
| Trace not visible | Check `AF_OTEL_EXPORTER_OTLP_ENDPOINT` and that the endpoint is reachable; spans batch ~5s |
