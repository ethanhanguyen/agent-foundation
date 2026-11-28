# FAQ

**Crews or Flows — which do I start with?**
Flows. Real applications need control (branching, retries, persistence); embed
Crews inside a Flow for the parts that benefit from agent autonomy. A bare Crew
is fine for experiments and pure research→report jobs.

**When do I write a custom tool vs use an MCP server?**
Custom `BaseTool` only for app-specific logic (business rules, bespoke
contracts). Anything that is a known external system (GitHub, Slack, Postgres,
browser, search) → MCP from `mcp/servers.jsonc`. Rationale: MCP needs zero
maintenance code and isolates auth.

**Why did my tool "fail" but the run succeeded?**
The tool returned an error *string*, which the agent treats as data and
narrates. Fix the tool to return `ToolFailure` — see `tools/template.py`. Then
failures appear in the admin failure feed.

**How do I stop an agent looping on the same tool call?**
CrewAI's repeated-call guard stops it automatically (warn at the 4th identical
call, stop at the 5th) and records a failure. Tune overall churn with
`AF_AGENT_MAX_ITER`.

**How do I change the model for one expensive step only?**
`build_llm(model="...")` at that call site; everything else inherits
`AF_LLM_MODEL`. See `flows/_template_flow.py::regenerate` for the pattern.

**Where do runs go when the process dies mid-flight?**
Flows decorated with `@persist` snapshot state to SQLite after each step.
Resume with `kickoff(inputs={"id": ...})` or fork with
`restore_from_state_id` — see docs/DEBUGGING.md.

**Can I run this without OpenAI?**
Yes. OpenRouter, Anthropic, Vercel AI Gateway, or a local Ollama/vLLM —
one env flip each (provider matrix in the README, details in
docs/CONFIGURATION.md).

**Is the admin console safe to expose?**
Not as-is — it is unauthenticated by design and binds to loopback. Terminate
auth at a reverse proxy (SSO/OIDC) in front of it for cloud deployments.

**How do I see what an agent actually did?**
Enable tracing (`AF_OTEL_EXPORTER_OTLP_ENDPOINT`) — every agent step, tool
call, and LLM interaction becomes a span in Jaeger/Langfuse/Datadog; logs
carry the same `trace_id` for correlation.

**Why SQLite for runs/approvals instead of Postgres?**
Zero-dependency default that survives everywhere, including a laptop.
`foundation.events.EventRecorder` is small and self-contained on purpose —
fork it to Postgres behind the same interface when you outgrow it.

**What runs in CI?**
Offline tests only: tools against dead endpoints, config validation, admin API
against a temp store, docs-sync checks. No LLM calls, no network. Kickoffs are
verified manually with a real key.

**How do I disable CrewAI's anonymous telemetry?**
`OTEL_SDK_DISABLED=true` (used by the test suite) — see CrewAI's telemetry docs.
