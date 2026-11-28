# Getting started

From clone to first verified run.

## 0. Prerequisites

- Python **3.10–3.13**
- [uv](https://docs.astral.sh/uv/) (`curl -LsSf https://astral.sh/uv/install.sh | sh`)
- An API key for at least one LLM provider (see the provider matrix in the README)

## 1. Install

```bash
uv sync
cp .env.example .env
```

Edit `.env` and pick one provider block (OpenAI, OpenRouter, Vercel AI
Gateway, or a local endpoint). Example for Vercel AI Gateway:

```
AF_LLM_MODEL=openai/anthropic/claude-sonnet-4
AF_LLM_BASE_URL=https://ai-gateway.vercel.sh/v1
AI_GATEWAY_API_KEY=your-key
```

## 2. Validate your wiring

```bash
uv run foundation validate
```

Checks, in order: required env keys, provider key presence, every crew config
parses, every tool reference resolves, tool registry coverage (no dead tools,
no missing tools), MCP server health, writable data directory. It exits
non-zero with a logged problem list — fix what it names before going further.

## 3. First crew

```bash
uv run foundation run-crew crews/research_crew/crew.jsonc \
       --inputs '{"topic": "AI Agents", "max_items": 5}'
```

What you'll see: structured logs (`run_started` → per-task logs → `run_finished`
with token usage). The run is recorded in the local store (`data/foundation.db`).

## 4. First flow

```bash
uv run foundation run-flow flows/_template_flow.py
```

A persisted flow: topic → LLM summary → quality router → accept/regenerate.

## 5. Observability (optional but recommended)

```bash
docker compose up -d jaeger
# in .env: AF_OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318/v1/traces
uv run foundation run-flow flows/_template_flow.py
open http://localhost:16686     # full span tree of your run
```

## 6. Admin console

```bash
uv run foundation serve-admin   # http://127.0.0.1:8600
```

Runs history, tool-failure feed, approval queue (approve/reject HITL gates),
kill-switch for running jobs.

## 7. Build your own

1. Read [PATTERNS.md](PATTERNS.md) for the decision tree.
2. Find your situation in [SCENARIOS.md](SCENARIOS.md) and copy the mapped
   scaffold.
3. Follow the hard rules in [../AGENTS.md](../AGENTS.md).
4. `uv run foundation validate && uv run pytest` before declaring done.
