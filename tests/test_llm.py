"""Provider generalization tests: direct providers + OpenAI-compatible gateways."""

from __future__ import annotations

import pytest


def _fresh_settings(model: str, base_url: str | None = None, api_key: str | None = None):
    from foundation.settings import Settings

    return Settings(llm_model=model, llm_base_url=base_url, llm_api_key=api_key)


@pytest.mark.parametrize(
    "model,expected",
    [
        ("openai/gpt-4o-mini", "OPENAI_API_KEY"),
        ("anthropic/claude-3-sonnet", "ANTHROPIC_API_KEY"),
        ("openrouter/anthropic/claude-3.5-sonnet", "OPENROUTER_API_KEY"),
        ("groq/llama3-70b", "GROQ_API_KEY"),
        ("ollama/llama3", None),
    ],
)
def test_provider_env_key_map(model: str, expected: str | None) -> None:
    assert _fresh_settings(model).model_provider_env_key() == expected


def test_gateway_mode_uses_gateway_key() -> None:
    """Vercel AI Gateway (OpenAI-compatible): base_url set → gateway key."""
    settings = _fresh_settings(
        "openai/claude-sonnet-4", base_url="https://ai-gateway.vercel.sh/v1"
    )
    assert settings.model_provider_env_key() == "AI_GATEWAY_API_KEY"


def test_gateway_mode_respects_openrouter_native_prefix() -> None:
    settings = _fresh_settings(
        "openrouter/openai/gpt-4o-mini", base_url="https://openrouter.ai/api/v1"
    )
    assert settings.model_provider_env_key() == "OPENROUTER_API_KEY"


def test_explicit_api_key_bypasses_env_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """AF_LLM_API_KEY set → validation must not demand the provider env var."""
    from foundation.settings import get_settings

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("AF_LLM_API_KEY", "sk-test")
    get_settings.cache_clear()
    try:
        from foundation.validate import validate

        _ok, problems = validate()
        assert not any("OPENAI_API_KEY" in p for p in problems)
    finally:
        get_settings.cache_clear()


def test_build_llm_passes_gateway_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """build_llm must forward base_url/api_key and use custom_openai gateway mode."""
    from foundation import llm as llm_module
    from foundation.settings import get_settings

    monkeypatch.setenv("AF_LLM_MODEL", "openai/anthropic/claude-sonnet-4")
    monkeypatch.setenv("AF_LLM_BASE_URL", "https://ai-gateway.vercel.sh/v1")
    monkeypatch.setenv("AF_LLM_API_KEY", "gateway-key")
    get_settings.cache_clear()
    try:
        llm = llm_module.build_llm()
        # CrewAI strips the "openai/" hop; the gateway receives the model id.
        assert llm.model == "anthropic/claude-sonnet-4"
        assert llm.base_url == "https://ai-gateway.vercel.sh/v1"
        assert llm.api_key == "gateway-key"
    finally:
        get_settings.cache_clear()


def test_gateway_mode_passes_gateway_key_without_af_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No AF_LLM_API_KEY: gateway mode must pick up AI_GATEWAY_API_KEY itself."""
    from foundation import llm as llm_module
    from foundation.settings import get_settings

    monkeypatch.setenv("AF_LLM_MODEL", "openai/zai/glm-5.3-flash")
    monkeypatch.setenv("AF_LLM_BASE_URL", "https://ai-gateway.vercel.sh/v1")
    monkeypatch.delenv("AF_LLM_API_KEY", raising=False)
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "vck-test")
    get_settings.cache_clear()
    try:
        llm = llm_module.build_llm()
        assert llm.api_key == "vck-test"
    finally:
        get_settings.cache_clear()


def test_build_llm_openrouter_native_ignores_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    from foundation import llm as llm_module
    from foundation.settings import get_settings

    monkeypatch.setenv("AF_LLM_MODEL", "openrouter/openai/gpt-4o-mini")
    monkeypatch.setenv("AF_LLM_BASE_URL", "https://example.com/v1")  # must not hijack
    get_settings.cache_clear()
    try:
        llm = llm_module.build_llm()
        assert llm.model == "openai/gpt-4o-mini"  # native provider keeps vendor id
        # Native OpenRouter provider ships its own endpoint; the AF_LLM_BASE_URL
        # hijack attempt must be ignored.
        assert llm.base_url == "https://openrouter.ai/api/v1"
    finally:
        get_settings.cache_clear()


def test_build_llm_rejects_unknown_tier() -> None:
    from foundation.llm import build_llm

    with pytest.raises(ValueError):
        build_llm(tier="bogus")


def test_wire_crew_llm_points_agents_at_settings_llm() -> None:
    from foundation.llm import wire_crew_llm

    class _Agent:
        llm = None

    class _Crew:
        agents: list = [_Agent(), _Agent()]  # noqa: RUF012 — test stub, never mutated

    crew = _Crew()
    wire_crew_llm(crew)
    assert all(agent.llm is not None for agent in crew.agents)
    assert crew.agents[0].llm is crew.agents[1].llm  # one shared instance


def test_wire_crew_llm_rejects_unknown_tier() -> None:
    from foundation.llm import wire_crew_llm

    with pytest.raises(ValueError):
        wire_crew_llm(object(), tier="bogus")