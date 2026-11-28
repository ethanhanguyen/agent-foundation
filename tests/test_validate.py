"""Startup validation gate + config/template wiring tests (offline)."""

from __future__ import annotations

from foundation import jsonc as jsonc_mod


def test_jsonc_parses_comments_and_trailing_commas() -> None:
    parsed = jsonc_mod.loads('{\n  // comment\n  "a": [1, 2,],\n}')
    assert parsed == {"a": [1, 2]}


def test_all_crew_configs_parse() -> None:
    from pathlib import Path

    crews = sorted(Path("crews").glob("**/crew.jsonc"))
    assert len(crews) >= 2  # _template_crew + research_crew must exist
    for path in crews:
        config = jsonc_mod.load(path)
        assert config["name"], path
        assert config["agents"], path
        assert config["tasks"], path


def test_validate_structural_clean() -> None:
    """Structural wiring must be clean; only env-key presence may complain."""
    from foundation.validate import validate

    ok, problems = validate()
    structural = [
        p
        for p in problems
        if not ("env" in p.lower() and ("key" in p.lower() or "expects" in p.lower()))
    ]
    assert structural == [], structural
    assert isinstance(ok, bool)


def test_validate_reports_missing_required_key() -> None:
    import os

    from foundation.settings import get_settings
    from foundation.validate import validate

    os.environ["AF_REQUIRED_ENV_KEYS"] = '["DEFINITELY_NOT_SET_XYZ"]'
    get_settings.cache_clear()
    try:
        ok, problems = validate()
        assert not ok
        assert any("DEFINITELY_NOT_SET_XYZ" in p for p in problems)
    finally:
        os.environ.pop("AF_REQUIRED_ENV_KEYS", None)
        get_settings.cache_clear()


def test_template_flow_imports() -> None:
    import importlib.util
    from pathlib import Path

    for flow_file in ("flows/_template_flow.py", "flows/pipeline.py"):
        spec = importlib.util.spec_from_file_location(Path(flow_file).stem, flow_file)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)  # imports crewai, builds classes — no kickoff


def test_mcp_config_valid() -> None:
    from foundation.validate import validate_mcp

    problems = validate_mcp(check_http=False)
    assert problems == [], problems