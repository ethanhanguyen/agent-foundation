# Patterns — choosing the right CrewAI primitive

## The two capability categories

**Action** capabilities give agents things to *do*: Tools, MCP servers, Apps.
**Context** capabilities shape what agents *know*: Skills (markdown procedures,
`skills=[]`) and Knowledge (RAG sources, `knowledge_sources=[]`).

**Skills are directories** — `skills/<name>/SKILL.md` with front-matter
(`name`, `description`) and a markdown body. Agents receive a search path
(`"skills": ["skills"]`) and discover skills from it; skill *content* activates
on demand. Company/app-specific skill packs can be attached post-load (see
agent-marketing-engine's `wire_company_pack`).

## Escalation ladder (cheapest thing that works)

1. **`build_llm().call(prompt)`** — single-shot transforms, classification,
   summarization. No agent loop, no tool overhead. Cheapest and fastest.
2. **`Agent.kickoff(prompt, response_format=SomeModel)`** — one agent, one
   structured output. Good for focused steps inside a Flow.
3. **Crew** — multiple role-playing agents collaborating on tasks. Autonomy,
   delegation, context chaining between tasks.
4. **Flow + Crews** — production shape: deterministic Python control flow
   wrapping autonomous crews. Branching, state, persistence, HITL.

## Crews vs Flows

- **Crew**: agents decide how to collaborate. Use when the *work* benefits from
  roles debating/iterating (research, writing, analysis).
- **Flow**: you decide the control flow. Use when business logic, ordering,
  branching, retries, or persistence matter. Flows *contain* crews.

## Structured output everywhere

- Task: `output_pydantic=Model` (Python crews) — agents return validated objects.
- Flow steps: return Pydantic models; state is `Flow[SomeState(BaseModel)]`.
- Tools: typed `args_schema` + typed return; override `format_output_for_agent`
  to control exactly what the agent sees (e.g. markdown) while Python callers
  still get the object.

## Reliability mechanics

- **ToolFailure** — return it instead of error strings; set
  `tool_failure_policy` (ignore|warn|raise) at tool→task→agent→crew level.
  Most specific wins; default warn (recorded + event emitted).
- **Repeated-call guard** — CrewAI auto-stops agents repeating identical tool
  calls (warn at 4th, stop at 5th). Also set `agent_max_iter` via settings.
- **Caching** — custom tools implement `cache_function` gated on success
  (never cache failures; CrewAI's cache manager handles reuse).
- **Retries** — HTTP goes through `foundation.io.http.request`
  (timeout/attempts/backoff from settings). Never hand-roll a retry loop.
- **Bounded regeneration** — when generated output must pass a quality bar,
  route: pass → next stage; fail & attempts < cap → retry with the verdict as
  corrective context; fail at cap → flag for a human. Never unbounded loops.
  This gates *items*. See `docs/SCENARIOS.md` row 18.
- **Goal steering gates *cycles*** — a loop with business objectives needs a
  second, higher-level gate: compare cycle outcomes to declared goals
  (`Goal`/`GoalStatus` reference models in `foundation/state.py`), branch on
  the cycle verdict (on_track → continue; needs_adjustment → steer the next
  cycle's plan; insufficient_data → fix measurement first), and keep strategy
  changes human-owned. See `docs/SCENARIOS.md` row 20.
- **Cost tiers** — `build_llm(tier="fast")` for volume steps, `tier="strong"`
  for judgment steps (settings-driven; falls back to `AF_LLM_MODEL`).
- **Cancellation** — long steps call `ensure_not_cancelled(run_id)`; the admin
  kill-switch sets the flag.

## Where config lives

- Model + temperature: `AF_LLM_MODEL` / `AF_LLM_TEMPERATURE` (settings), or
  per-agent `"llm"` in agent jsonc for cost routing.
- **JSON crews and the LLM**: `load_crew()` agents default to CrewAI's own
  model, not `AF_LLM_MODEL`. Call `wire_crew_llm(crew)` right after
  `load_crew()` (the CLI's `run-crew` does this for you) to point every agent
  at central settings — with an optional `tier="fast"|"strong"`.
- **Gateway keys**: in gateway mode `build_llm()` passes `AI_GATEWAY_API_KEY`
  explicitly so the OpenAI-compatible client needs no `OPENAI_API_KEY`.
- Tools: agent jsonc `"tools": ["custom:<name>", "SerperDevTool", ...]`.
- MCP servers: `mcp/servers.jsonc` catalog; agents opt in via `mcps=[...]`.
- Defaults for `{placeholder}` inputs: crew.jsonc `"inputs"` block.
