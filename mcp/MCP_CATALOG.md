# MCP Server Catalog

## What MCP is and why it beats hand-written tools

The Model Context Protocol is a standard for exposing tools to agents over a
server. CrewAI consumes MCP servers config-only (`mcps=[...]` on an agent) —
no wrapper code, no import wiring. Choose **MCP** when the capability is a
known external system; choose a **custom `BaseTool`** only when the logic is
app-specific (business rules, internal APIs with bespoke contracts).

Why MCP wins for external systems:

- **Zero maintenance code** — the server is maintained upstream (official where possible)
- **Auth isolated** — keys live in the server's env, not sprinkled through your codebase
- **Hot-swappable** — enable/disable via `mcp/servers.jsonc`, validated at startup
- **Shared** — one server serves every agent in every crew

## Curated catalog (configured in `mcp/servers.jsonc`)

| Server | What it does | Why include it |
| --- | --- | --- |
| **filesystem** (Anthropic ref) | Read/write/search local files with sandboxed roots | Safe baseline file access; path-scoped permissions |
| **github** (official) | Repos, PRs, issues, code search | Most common real-world integration; official, maintained |
| **playwright** (top-starred) | Drives a real browser: navigate, click, fill, screenshot | Handles JS-heavy sites and web-app QA where plain scrapers fail |
| **context7** | Fresh library/API docs on demand | Kills stale-API hallucination; agents self-serve current docs |
| **firecrawl** | Scrape/crawl sites into clean markdown | Reliable structured web content for research crews |
| **brave-search** | Web search API | Cheap search without per-query LLM cost |
| **postgres** (Anthropic ref) | SQL access to a Postgres DB | Data-backed crews (reporting, analytics) without custom SQL tools |
| **memory** (Anthropic ref) | Persistent knowledge graph across sessions | Long-lived agents that remember prior runs |
| **slack** (official) | Post/read Slack messages | The "act on the result" step of real workflows |
| **linkedin** | Company page/profile posting via LinkedIn's official REST API | Organic publishing from agents; no ToS gray zone |
| **buffer** | Multi-channel social scheduling (LinkedIn/X/Facebook) | One scheduling surface for the capture-and-schedule pattern |
| **resend** | Transactional/newsletter email sending | The email leg of distribution workflows |

Also worth knowing: **fastmcp** (Python framework, 28k+ stars) — when no
catalog server fits, write one MCP server instead of N scattered custom tools.

## Rules

1. Every entry in `servers.jsonc` has `transport` + connection details, else
   `foundation validate` / `healthcheck-mcp` fails.
2. Only set `enabled: true` for servers you use — each is a supply-chain surface.
3. Secrets go in `.env`, referenced by name in the server's `env` block —
   never inline in this file.
4. Verify connectivity before first kickoff: `uv run foundation healthcheck-mcp`.
