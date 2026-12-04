# Configuration

Every setting is an environment variable prefixed `AF_` (or a line in `.env`),
declared once in `src/foundation/settings.py`. This table is kept in sync with
that file by `tests/test_docs_sync.py` — if you add a setting, add a row.

## All settings

| Setting | Type | Default | Purpose |
| --- | --- | --- | --- |
| `AF_APP_NAME` | str | `"agent-foundation"` | Display name in logs/traces metadata |
| `AF_ENVIRONMENT` | str | `development` | `development` / `staging` / `production` |
| `AF_DATA_DIR` | Path | `./data` | Root for runtime artifacts (cancel flags) |
| `AF_LOG_LEVEL` | str | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `AF_LOG_JSON` | bool | `false` | `true` → JSON lines on stdout for cloud log drains |
| `AF_DATABASE_PATH` | Path | `./data/foundation.db` | SQLite store for runs, failures, approvals |
| `AF_LLM_MODEL` | str | `openai/gpt-4o-mini` | LiteLLM-style model string |
| `AF_LLM_TEMPERATURE` | float | `0.7` | Default sampling temperature |
| `AF_LLM_BASE_URL` | str \| null | — | OpenAI-compatible gateway endpoint (Vercel AI Gateway, LiteLLM proxy, Ollama, vLLM) |
| `AF_LLM_API_KEY` | str \| null | — | Explicit key override; else provider env var is used |
| `AF_AGENT_MAX_ITER` | int | `10` | Max tool-use iterations per agent (wired into every governed agent at load) |
| `AF_PERMISSIONS_MODE` | str | `grants` | Tool-permission enforcement: `off` \| `grants` (enforce where `tool_permissions` declared in agent settings) \| `strict` (deny-by-default for scoped tools) |
| `AF_MAX_TOOL_CALLS` | int | `50` | Per-run tool-call ceiling; 0 disables |
| `AF_MAX_RUN_SECONDS` | int | `0` | Per-run wall-clock ceiling for tool activity; 0 disables |
| `AF_TOOL_REPEAT_LIMIT` | int | `3` | Identical (tool, args) calls in a row before the loop breaker fires |
| `AF_BREAKER_THRESHOLD` | int | `3` | Consecutive tool failures before that tool's circuit opens |
| `AF_FLOW_APPROVAL_REQUIRED` | bool | `false` | Template flow blocks on the admin approval queue before its final step |
| `AF_HTTP_TIMEOUT_SECONDS` | float | `30.0` | Timeout for all outbound HTTP |
| `AF_RETRY_ATTEMPTS` | int | `3` | Retry attempts for transport errors and 429/5xx |
| `AF_RETRY_BACKOFF_SECONDS` | float | `1.0` | Base backoff (linear: attempt × value) |
| `AF_OTEL_EXPORTER_OTLP_ENDPOINT` | str \| null | — | OTLP/HTTP trace endpoint; unset = tracing off |
| `AF_OTEL_SERVICE_NAME` | str | `agent-foundation` | `service.name` resource attribute |
| `AF_CREWAI_TRACING_ENABLED` | bool | `false` | CrewAI's built-in trace buffer |
| `AF_CREWAI_TRACE_MAX_SPANS` | int | `1000` | CrewAI trace buffer span cap |
| `AF_CREWAI_TRACE_MAX_BYTES` | int | `8388608` | CrewAI trace buffer byte cap (8 MiB) |
| `AF_APPROVAL_POLL_INTERVAL_SECONDS` | float | `2.0` | Poll rate while waiting on an admin decision |
| `AF_APPROVAL_TIMEOUT_SECONDS` | float | `3600.0` | Give up on approvals after this long |
| `AF_SLACK_WEBHOOK_URL` | str | `""` | Optional Slack ping when an approval gate opens |
| `AF_MODEL_FAST` | str | `""` | Cost tier for volume steps (`build_llm(tier="fast")`); empty → `AF_LLM_MODEL` |
| `AF_MODEL_STRONG` | str | `""` | Cost tier for judgment steps (`build_llm(tier="strong")`); empty → `AF_LLM_MODEL` |
| `AF_ADMIN_HOST` | str | `127.0.0.1` | Admin API bind address |
| `AF_ADMIN_PORT` | int | `8600` | Admin API port |
| `AF_REQUIRED_ENV_KEYS` | list | `[]` | JSON list of env vars that must exist before kickoff |

## Provider key variables (not `AF_`-prefixed)

Read directly by provider SDKs / the validator:

| Variable | Used when |
| --- | --- |
| `OPENAI_API_KEY` | `AF_LLM_MODEL=openai/...` |
| `ANTHROPIC_API_KEY` | `AF_LLM_MODEL=anthropic/...` |
| `OPENROUTER_API_KEY` | `AF_LLM_MODEL=openrouter/...` |
| `AI_GATEWAY_API_KEY` | `AF_LLM_BASE_URL` set (gateway mode) and model not `openrouter/` |
| `SERPER_API_KEY` | a crew config uses `SerperDevTool` |

Precedence: `AF_LLM_API_KEY` > provider env var.

## Rules

1. Adding a setting means: `settings.py` field + a row here + `.env.example`
   line (when user-facing). `tests/test_docs_sync.py` enforces the table.
2. Never hardcode a value that belongs here — import `get_settings()` instead.
3. Never commit `.env`.
