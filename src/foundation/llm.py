"""Provider-agnostic LLM factory. The only place LLM instances are built.

Routing (verified against CrewAI's LLM._resolve_route):
- No base_url → native LiteLLM-style provider string ("openai/...", "openrouter/...", ...).
- base_url set + model with "openrouter/" prefix → native OpenRouter provider
  (base_url ignored; OpenRouter needs no gateway hop).
- base_url set otherwise → CrewAI `custom_openai` mode: any model id is sent
  verbatim over the OpenAI-compatible protocol (Vercel AI Gateway, LiteLLM
  proxy, Ollama, vLLM...).
"""

from __future__ import annotations

import structlog
from crewai import LLM

from foundation.settings import get_settings

log = structlog.get_logger(__name__)


def build_llm(
    model: str | None = None, temperature: float | None = None, tier: str | None = None
) -> LLM:
    """Build an LLM from central settings.

    Override per call site only when a step genuinely needs a different model
    (cost routing); otherwise all agents/flows inherit AF_LLM_MODEL.

    `tier` selects the configured cost tier: "fast" (AF_MODEL_FAST) for volume
    steps, "strong" (AF_MODEL_STRONG) for judgment steps. An unset tier setting
    falls back to AF_LLM_MODEL, so a single-model setup stays one-knob.
    """
    settings = get_settings()
    resolved_model = model
    if tier is not None and model is None:
        tiered = {"fast": settings.model_fast, "strong": settings.model_strong}.get(tier)
        if tiered is None:
            raise ValueError(f"Unknown model tier '{tier}': use 'fast' or 'strong'")
        resolved_model = tiered or settings.llm_model
        log.debug("llm_tier_resolved", tier=tier, model=resolved_model)
    resolved_model = resolved_model or settings.llm_model
    is_openrouter_native = resolved_model.startswith("openrouter/")
    kwargs: dict[str, object] = {"temperature": temperature}
    if temperature is None:
        kwargs["temperature"] = settings.llm_temperature
    if settings.llm_base_url and not is_openrouter_native:
        kwargs["base_url"] = settings.llm_base_url
        kwargs["custom_openai"] = True
    elif settings.llm_base_url and is_openrouter_native:
        # Native OpenRouter provider ships its own endpoint; a configured
        # base_url would silently hijack it. Never forward, and say so.
        log.warning(
            "base_url_ignored_for_openrouter",
            model=resolved_model,
            ignored_base_url=settings.llm_base_url,
            hint='To route OpenRouter through a proxy, use model "openai/<id>" + AF_LLM_BASE_URL',
        )
    if settings.llm_api_key:
        kwargs["api_key"] = settings.llm_api_key
    elif settings.llm_base_url and not is_openrouter_native:
        # Gateway mode: CrewAI's custom_openai client looks for OPENAI_API_KEY by
        # default. Feed it the gateway key explicitly so one env var is enough.
        import os

        gateway_key = os.environ.get("AI_GATEWAY_API_KEY")
        if gateway_key:
            kwargs["api_key"] = gateway_key
    return LLM(model=resolved_model, **kwargs)  # type: ignore[arg-type]


def wire_crew_llm(crew: object, tier: str | None = None) -> None:
    """Point every agent in a loaded JSON crew at the settings-configured LLM.

    JSON crew configs predate the AF_LLM_MODEL setting: agents without an
    explicit "llm" fall back to CrewAI's own default model. Call this right
    after load_crew() so the crew honors central config (and cost tiers).
    """
    llm = build_llm(tier=tier)
    agents = list(getattr(crew, "agents", None) or [])
    for agent in agents:
        agent.llm = llm
    log.info("crew_llm_wired", agents=len(agents), tier=tier or "default")