"""Docs-sync tests: documentation cannot drift from code.

- CONFIGURATION.md must document every settings field.
- SCENARIOS.md must reference only files that exist.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest


def _settings_field_names() -> set[str]:
    from foundation.settings import Settings

    return set(Settings.model_fields.keys())


def test_configuration_docs_cover_all_settings() -> None:
    doc = Path("docs/CONFIGURATION.md").read_text()
    documented = {name.lower() for name in re.findall(r"`AF_([A-Z0-9_]+)`", doc)}
    missing = sorted(f for f in _settings_field_names() if f.lower() not in documented)
    assert missing == [], f"Settings missing from docs/CONFIGURATION.md: {missing}"


def test_env_example_covers_user_facing_settings() -> None:
    env = Path(".env.example").read_text()
    documented = {name.lower() for name in re.findall(r"^#?\s*AF_([A-Z0-9_]+)=", env, re.MULTILINE)}
    # Internal-only fields (consumed by tests/framework, not operators) are exempt.
    internal = {"app_name"}
    missing = sorted(f for f in _settings_field_names() - internal if f.lower() not in documented)
    assert missing == [], f"Settings missing from .env.example: {missing}"


def test_scenario_scaffolds_exist() -> None:
    doc = Path("docs/SCENARIOS.md").read_text()
    referenced = set(re.findall(r"`((?:crews|flows|tools|mcp|src|docs)/[\w/.\-]+)`", doc))
    missing = [path for path in referenced if not Path(path).exists()]
    assert missing == [], f"SCENARIOS.md references missing files: {missing}"


def test_readme_doc_links_resolve() -> None:
    readme = Path("README.md").read_text()
    linked = set(re.findall(r"\((docs/[\w./-]+\.md|mcp/[\w./-]+\.md|AGENTS\.md)\)", readme))
    missing = [path for path in linked if not Path(path).exists()]
    assert missing == [], f"README links missing files: {missing}"


@pytest.mark.parametrize(
    "doc", ["docs/PATTERNS.md", "docs/MONITORING.md", "docs/DEBUGGING.md", "docs/GETTING_STARTED.md"]
)
def test_docs_no_stale_setting_names(doc: str) -> None:
    """Any AF_* name mentioned in docs must be a real setting."""
    fields = {f.lower() for f in _settings_field_names()}
    text = Path(doc).read_text()
    mentioned = {name.lower() for name in re.findall(r"`AF_([A-Z0-9_]+)`", text)}
    stale = sorted(mentioned - fields)
    assert stale == [], f"{doc} mentions unknown settings: {stale}"