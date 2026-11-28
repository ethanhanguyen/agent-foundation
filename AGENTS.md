# AGENTS.md — rules for AI builders working in this repo

This is a **generic CrewAI application foundation**. Any agent or human building
here must follow these rules. Read `docs/PATTERNS.md` first for architecture,
`docs/SCENARIOS.md` to pick a pattern for a new problem.

## Decision tree (what primitive to use)

| Need | Use |
| --- | --- |
| One-shot transform, no agency | `foundation.llm.build_llm().call(...)` — no agent |
| Role-based autonomous collaboration | Crew (JSON-first: `crews/<name>/crew.jsonc` + `agents/*.jsonc`) |
| Business logic, branching, state, retries | Flow (`flows/`), crews embedded via `load_crew` |
| Agent must DO something external | Tool (`custom:<name>` from registry) or MCP server |
| Agent must KNOW something | `skills=[]` (procedures — see `skills/_template_skill.md`) or `knowledge_sources=[]` (facts — see `knowledge/_template_knowledge.md`) |
| Flow needs durable scratch state | `tools/store.py` (`store_set/get/list` + `custom:store`) |

**Tool vs MCP:** custom `BaseTool` only for app-specific logic. Known external
systems (GitHub, Slack, Postgres, browser, search) → MCP from `mcp/servers.jsonc`.

**`custom:<name>` in JSON crews resolves to `<crew_dir>/tools/<name>.py`** —
CrewAI's loader executes that file directly and never consults the central
registry. Keep implementations in the repo-root `tools/` (single source of
truth, registered + coverage-checked) and add a thin crew-local adapter that
re-exports the class. See agent-marketing-speedai for the working pattern.

## Hard rules

1. **No magic numbers or hardcoded values.** Every tunable lives in
   `src/foundation/settings.py` (`AF_*` env) and `.env.example` mirrors it 1:1.
   Adding a setting requires updating both.
2. **Validate data at every boundary.** Crew inputs/outputs and Flow states are
   Pydantic models (`foundation/state.py`). Task `guardrails` validate context.
   Tool inputs get `args_schema`; typed outputs are Pydantic models.
3. **No silent failures.** Tools return `ToolFailure` (never error strings).
   `tool_failure_policy` is set explicitly where consequences matter. All events
   flow through `foundation.events` / structlog — a problem you can see, or the
   startup validator blocks the run before it starts.
4. **No dead, unwired, or duplicated code.** New tools register in
   `tools/registry.py` and get referenced by a config (or marked internal).
   `foundation validate` enforces coverage. LLMs are built only via
   `foundation.llm.build_llm`. HTTP only via `foundation.io.http.request`.
5. **Logging is structured and correlated.** Use `foundation.logging.get_logger`.
   New run → `new_run_id()`. Log every step start/end, every tool call, every
   error with context fields — never `print()`.
6. **Templates stay runnable.** `_template_*` files are smoke-tested in CI;
   keep them working when you evolve patterns.
7. **Tests are offline.** No LLM/network in CI: tools are tested against dead
   endpoints + mocks, crews by config validation, flows by import. Manual
   kickoff verifies LLM behavior.

## Workflow

1. `uv sync` after touching dependencies.
2. `uv run foundation validate` before any kickoff.
3. `uv run pytest` before declaring done.
4. New scenario? Check `docs/SCENARIOS.md` — copy the mapped template, don't
   design from scratch.
5. Secrets only in `.env` (never committed), referenced by name in configs.
