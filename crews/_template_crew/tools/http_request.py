"""Crew-local adapter for the shared http_request tool.

CrewAI's JSON loader resolves `custom:<name>` by executing `<crew_dir>/tools/<name>.py`
directly — it never consults the central registry (see AGENTS.md). This thin module
re-exports the shared implementation so the loader's resolution works; the logic
lives in tools/template.py and stays in one place.
"""

from tools.template import HttpRequestTool, ToolFailure, create_http_request_tool  # noqa: F401

tool = create_http_request_tool()