# Scenarios — pattern → scaffold mapping

Each row: the real-world situation, the pattern to use, and the exact file to
copy. A builder picks a row, copies the scaffold, edits — no design from scratch.

| # | Scenario | Pattern | Copy from | Key mechanism |
|---|----------|---------|-----------|---------------|
| 1 | Simple Q&A / one-shot transform | bare LLM call | `flows/_template_flow.py::summarize` | `build_llm().call()`, no agent |
| 2 | Research → report | Crew, sequential | `crews/research_crew/` | task `context` chaining |
| 3 | Pipeline with business logic | Flow + crew | `flows/pipeline.py` | `@start/@listen`, `load_crew` |
| 4 | Long-running / resumable job | Flow + `@persist` | `flows/_template_flow.py` | SQLite snapshots, `restore_from_state_id` |
| 5 | Approval / review gate | HITL + routing | `flows/_template_flow.py` (router) + `foundation.events.request_approval` | `@router` on decision |
| 6 | Fan-out / fan-in (parallel steps) | multiple `@start()` + `and_` | docs/PATTERNS.md | parallel starts, `@listen(and_(...))` join |
| 7 | Scheduled / recurring job | Flow entrypoint + external cron | `flows/pipeline.py::kickoff` | stateless kickoff, persisted state |
| 8 | Webhook / event-triggered | programmatic kickoff | `foundation.cli.cmd_run_flow` | `flow.kickoff(inputs=...)` from a route |
| 9 | External SaaS actions | MCP server | `mcp/servers.jsonc` | `mcps=[...]`, config-only |
| 10 | Domain expertise / procedures | Skill | `skills/_template_skill/SKILL.md` | skill **directories** (`skills/<name>/SKILL.md`); agents point at the `skills/` search path |
| 11 | Company knowledge / facts | Knowledge | `knowledge/` | `knowledge_sources=[...]` RAG |
| 12 | Flaky external API | `ToolFailure` + retries | `tools/template.py` | retryable flag, `tool_failure_policy` |
| 13 | Agent stuck in loops | repeated-call guard | settings `AF_AGENT_MAX_ITER` | auto-stop + recorded failure |
| 14 | Cost control | model routing per step | `flows/_template_flow.py::regenerate` | per-call `build_llm(model=...)` |
| 15 | Machine-readable output | typed outputs | `foundation/state.py` + `tools/template.py` | `output_pydantic`, Pydantic tool results |
| 16 | Batch over many inputs | `kickoff_for_each` | docs/PATTERNS.md | per-item metrics, isolated state |
| 17 | Staged multi-crew pipeline | crews chained by contracts in one flow | `flows/pipeline.py` + `foundation/state.py` | crew output parsed into a Pydantic contract per stage |
| 18 | Bounded regeneration (quality gate) | `@router` + verdict-as-context retries | `flows/_template_flow.py::regenerate` | retry prompt carries the failure verdict; escalate at cap |
| 19 | Durable scratch state for flows | generic store tool | `tools/store.py` | namespaced keys, `store_set/get/list` helpers |
| 20 | Objective-driven loop (cycle steering) | goal contracts + steer router | `foundation/state.py` (`Goal`, `GoalStatus`) | analyst scores goals → cycle verdict → next cycle steered; strategy changes stay human-owned. Live exemplar: the marketing engine repo's engine flow |

## Adding a new scenario

1. Find the closest row; copy its scaffold.
2. Follow AGENTS.md hard rules (settings, validation, logging, registry).
3. Add a row here pointing at your new example so the next builder finds it.
