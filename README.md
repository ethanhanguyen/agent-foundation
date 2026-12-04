# agent-foundation

[![CI](https://github.com/ethanhanguyen/agent-foundation/actions/workflows/ci.yml/badge.svg)](https://github.com/ethanhanguyen/agent-foundation/actions/workflows/ci.yml)

A production-grade foundation for building real-world applications on
[CrewAI](https://github.com/crewAIInc/crewAI) — multi-agent crews, event-driven
flows, typed tools, MCP integrations, observability, and an admin console.
Wired, validated, and logged from the first commit.

![agent-foundation demo](demo.gif)

*`foundation validate` proving the wiring before kickoff · the full offline test suite passing*

## Why

Starting a CrewAI project usually means re-solving the same problems: where do
settings live, how do tools get wired to configs, what happens when a tool
fails silently, how do you debug a run after the fact, how do you watch cost.
This repo answers all of them once, so builders spend their time on the
application, not the scaffolding.

- **Config-driven** — every tunable in one settings module (`AF_*` env vars),
  `.env.example` kept in sync by a test. Zero magic numbers.
- **Fail-fast** — `foundation validate` proves env keys, crew configs, tool
  wiring, MCP reachability, and storage *before* any kickoff.
- **Governed at runtime** — every tool call passes a governance checkpoint:
  capability-scoped permissions (`AF_PERMISSIONS_MODE`), per-run budgets
  (`AF_MAX_TOOL_CALLS`, `AF_MAX_RUN_SECONDS`), loop detection on identical
  (tool, args) calls, and a per-tool circuit breaker. Denials, breaks, and
  budget stops are recorded events — an agent cannot loop forever, and a
  poisoned tool call cannot exceed its grants.
- **Durable and resumable** — flows persist per-step state; a dead run resumes
  with `foundation resume-flow <path> --state-id <uuid>` (list points with
  `foundation flow-states`). Death mid-run is a test, not a claim.
- **Nothing silent** — structured JSON logs with `run_id`/`trace_id` on every
  line; tool failures recorded as data; admin kill-switch and approval gates.
- **Provider-agnostic** — OpenAI, Anthropic, OpenRouter, Vercel AI Gateway,
  Ollama, vLLM: one env flip each. See the matrix below.

## Quick start

```bash
uv sync                                        # install (requires uv, Python 3.10–3.13)
cp .env.example .env                           # then set your model key
uv run foundation validate                     # fail-fast wiring check
uv run foundation run-crew crews/research_crew/crew.jsonc \
       --inputs '{"topic": "AI Agents"}'
uv run foundation serve-admin                  # http://127.0.0.1:8600
```

## LLM providers

| Provider | `AF_LLM_MODEL` | Extra env | Notes |
| --- | --- | --- | --- |
| OpenAI direct | `openai/gpt-4o-mini` | `OPENAI_API_KEY` | default |
| Anthropic direct | `anthropic/claude-sonnet-4` | `ANTHROPIC_API_KEY` | native provider |
| OpenRouter | `openrouter/anthropic/claude-3.5-sonnet` | `OPENROUTER_API_KEY` | native provider, any model on the router |
| Vercel AI Gateway | `openai/<model-id>` | `AI_GATEWAY_API_KEY` + `AF_LLM_BASE_URL=https://ai-gateway.vercel.sh/v1` | OpenAI-compatible protocol, gateway model ids |
| Local (Ollama / vLLM) | `openai/llama3` | — | `AF_LLM_BASE_URL=http://localhost:11434/v1` |
| LiteLLM proxy | `openai/<deployment>` | `AF_LLM_API_KEY` | any `AF_LLM_BASE_URL` |

All of this is one code path (`src/foundation/llm.py`) verified by
`tests/test_llm.py`.

## Architecture

```mermaid
flowchart LR
    IN([inputs]) --> F["Flows<br/>control: state · routing · persistence"]
    F -- embeds --> C["Crews<br/>autonomy: roles · tasks · tools"]
    C --> T["Tools<br/>typed registry"]
    C -. catalog config .-> M["MCP servers<br/>+ healthcheck"]
    T -.-> B[/"every boundary:<br/>Pydantic in/out · guardrails · ToolFailure"/]
    M -.-> B
    K([kickoff]) --> O["OTel spans → Jaeger / Langfuse / Datadog<br/>(one env var)"]
    K --> E[("event bus → SQLite<br/>runs · failures · approvals")]
    E --> A["Admin UI"]
    K --> S["structlog JSON<br/>→ stdout → cloud log drain"]
```

## Layout

| Path | Purpose |
| --- | --- |
| `src/foundation/` | Settings, logging, LLM factory, events, tracing, validation, CLI |
| `tools/` | Reusable custom tools + string-keyed registry (`custom:<name>`) |
| `mcp/` | Curated MCP server catalog + healthcheck |
| `crews/` | JSON-first crews (`crew.jsonc` + `agents/*.jsonc`) |
| `flows/` | Flow orchestration (state, routing, persistence, HITL) |
| `skills/` | Markdown procedures injected into agents (`skills=[]`) |
| `knowledge/` | RAG fact sources (`knowledge_sources=[]`) |
| `admin/` | Admin console: runs, failures, approvals, kill-switch |
| `tests/` | Offline tests — no LLM or network in CI |
| `docs/` | Guides for every stage from first run to production |

## Documentation

| Doc | Read it when... |
| --- | --- |
| [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md) | you're new — install to first verified run |
| [docs/PATTERNS.md](docs/PATTERNS.md) | choosing between Crews, Flows, bare LLM calls, tools, MCP |
| [docs/SCENARIOS.md](docs/SCENARIOS.md) | mapping a real-world problem to a scaffold to copy |
| [docs/CONFIGURATION.md](docs/CONFIGURATION.md) | looking up any `AF_*` setting |
| [docs/MONITORING.md](docs/MONITORING.md) | deploying with observability + admin console |
| [docs/DEBUGGING.md](docs/DEBUGGING.md) | a run misbehaved and you need to see or replay it |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | you want the full module and data-flow picture |
| [mcp/MCP_CATALOG.md](mcp/MCP_CATALOG.md) | deciding MCP server vs custom tool |
| [AGENTS.md](AGENTS.md) | you're an AI builder working in this repo |

## Scenario → scaffold

Sixteen core patterns plus three pipeline patterns (rows 17–19), each mapped to
the exact file to copy — research→report crews, resumable flows, approval gates,
fan-out/fan-in, scheduled jobs, webhooks, batch processing, cost routing, and
more. Start at [docs/SCENARIOS.md](docs/SCENARIOS.md).

## Deployment

```bash
docker compose up -d         # admin console + Jaeger (traces) locally
docker build -t agent-foundation .   # production image (CMD: admin console)
```

Cloud checklist: `AF_LOG_JSON=true`, point `AF_OTEL_EXPORTER_OTLP_ENDPOINT` at
your APM, mount `./data` (SQLite) on persistent storage, terminate auth at a
reverse proxy in front of the admin API. Details: [docs/MONITORING.md](docs/MONITORING.md).

## Development

```bash
uv run pytest                    # 69 offline tests — governance, durability, injection scenarios
uv run ruff check src tools admin tests
uv run mypy src
```

Builder rules and workflows live in [AGENTS.md](AGENTS.md) — read it before
contributing code or configs.

## License

MIT.
