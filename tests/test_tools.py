"""Tool template + registry tests (offline, no network)."""

from __future__ import annotations

import pytest

from tools.registry import coverage_report, registered_names, resolve


def test_registry_has_template_tool() -> None:
    assert "http_request" in registered_names()


def test_resolve_custom_tool() -> None:

    tool = resolve("custom:http_request")
    assert tool.name == "http_request"


def test_resolve_unknown_raises() -> None:

    with pytest.raises(KeyError):
        resolve("custom:does_not_exist")


def test_coverage_report_clean() -> None:

    report = coverage_report({"custom:http_request", "SerperDevTool"})
    assert report == {"missing": [], "unused": []}


def test_coverage_report_flags_missing_and_unused() -> None:

    report = coverage_report({"custom:ghost"})
    assert report["missing"] == ["ghost"]
    assert "http_request" in report["unused"]


def test_tool_returns_failure_for_dead_endpoint() -> None:
    from crewai.tools.tool_failure import ToolFailure

    from tools.template import HttpRequestTool

    tool = HttpRequestTool()
    result = tool.run(url="http://127.0.0.1:9/unreachable")
    assert isinstance(result, ToolFailure)
    assert result.retryable is True


def test_store_roundtrip() -> None:
    from tools.store import StoreTool, store_get, store_list, store_set

    store_set("test:key1", "value1")
    store_set("test:key2", "value2")
    assert store_get("test:key1") == "value1"
    assert "test:key1" in store_list("test:")
    tool = StoreTool()
    got = tool._run(action="get", key="test:key1")
    assert got.ok and got.value == "value1"
    missing = tool._run(action="get", key="test:nope")
    assert not missing.ok
    listed = tool._run(action="list", namespace="test:")
    assert set(listed.keys) >= {"test:key1", "test:key2"}


def test_build_llm_tier_validation() -> None:
    import pytest

    from foundation.llm import build_llm

    with pytest.raises(ValueError):
        build_llm(tier="bogus")


def test_tool_cache_only_success() -> None:
    from tools.template import HttpRequestResult, _http_cache_function

    ok = HttpRequestResult(url="u", status=200, body="", elapsed_ms=1)
    bad = HttpRequestResult(url="u", status=500, body="", elapsed_ms=1)
    assert _http_cache_function({}, ok) is True
    assert _http_cache_function({}, bad) is False