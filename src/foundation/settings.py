"""Central configuration. Every tunable lives here — no magic numbers elsewhere.

Each field maps 1:1 to an `AF_`-prefixed environment variable (see .env.example).
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AF_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Core
    app_name: str = "agent-foundation"
    environment: str = "development"  # development | staging | production
    data_dir: Path = Path("./data")

    # Logging / debugging
    log_level: str = "INFO"  # DEBUG | INFO | WARNING | ERROR
    log_json: bool = False

    # Local event/approval store
    database_path: Path = Path("./data/foundation.db")

    # LLM (LiteLLM-style model strings, e.g. "openai/gpt-4o-mini")
    llm_model: str = "openai/gpt-4o-mini"
    llm_temperature: float = 0.7
    # Optional OpenAI-compatible gateway (Vercel AI Gateway, OpenRouter-as-gateway,
    # LiteLLM proxy, Ollama, vLLM). When set, use model prefix "openai/<model>".
    llm_base_url: str | None = None
    # Explicit key override; when unset, validation falls back to the provider's
    # standard env var (OPENAI_API_KEY, OPENROUTER_API_KEY, AI_GATEWAY_API_KEY, ...).
    llm_api_key: str | None = None
    agent_max_iter: int = 10

    # Runtime governance (see foundation/governance.py)
    permissions_mode: str = "grants"  # off | grants (enforce where declared) | strict (deny-by-default)
    max_tool_calls: int = 50          # per-run tool-call ceiling; 0 disables
    max_run_seconds: int = 0          # per-run wall-clock ceiling; 0 disables
    tool_repeat_limit: int = 3        # identical (tool, args) calls in a row before loop-break
    breaker_threshold: int = 3        # consecutive failures before a tool's circuit opens
    flow_approval_required: bool = False  # template flow blocks on the admin approval queue

    # Reliability
    http_timeout_seconds: float = 30.0
    retry_attempts: int = 3
    retry_backoff_seconds: float = 1.0

    # Custom tool caching (success-gated; CrewAI's cache manager handles reuse)

    # Tracing / observability (OTLP over HTTP, works with Jaeger/Langfuse/Datadog/Grafana)
    otel_exporter_otlp_endpoint: str | None = None
    otel_service_name: str = "agent-foundation"
    crewai_tracing_enabled: bool = False
    crewai_trace_max_spans: int = 1000
    crewai_trace_max_bytes: int = 8_388_608  # 8 MiB, mirrors CrewAI's documented default

    # Human approvals (admin-gated HITL)
    approval_poll_interval_seconds: float = 2.0
    approval_timeout_seconds: float = 3600.0
    # Optional Slack ping when an approval gate opens (empty = off)
    slack_webhook_url: str = ""

    # Model tiers (cost routing): cheap models for volume steps, strong for judgment.
    # Empty string falls back to llm_model so a single-model setup stays one-knob.
    model_fast: str = ""
    model_strong: str = ""

    # Admin console
    admin_host: str = "127.0.0.1"
    admin_port: int = 8600

    # Startup validation: env var names that MUST be set before any kickoff.
    # Parsed from JSON, e.g. AF_REQUIRED_ENV_KEYS='["OPENAI_API_KEY"]'
    required_env_keys: list[str] = []

    def ensure_dirs(self) -> None:
        """Create data directories. Idempotent."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)

    def export_crewai_env(self) -> None:
        """Publish CrewAI-specific knobs as env vars so the framework picks them up.

        Uses setdefault: an explicitly set env var always wins over settings.
        """
        os.environ.setdefault(
            "CREWAI_TRACING_ENABLED", str(self.crewai_tracing_enabled).lower()
        )
        os.environ.setdefault("CREWAI_EPHEMERAL_TRACE_MAX_SPANS", str(self.crewai_trace_max_spans))
        os.environ.setdefault("CREWAI_EPHEMERAL_TRACE_MAX_BYTES", str(self.crewai_trace_max_bytes))

    def model_provider_env_key(self) -> str | None:
        """Best-effort env var name for the configured LLM provider.

        Explicit AF_LLM_API_KEY always wins (checked by callers). Gateways that
        speak the OpenAI protocol route through their own key env vars.
        """
        if self.llm_base_url:
            # Gateway mode: model may still be prefixed openrouter/ (native
            # LiteLLM provider) — respect that, otherwise it's the gateway key.
            prefix = self.llm_model.split("/", 1)[0].lower()
            if prefix == "openrouter":
                return "OPENROUTER_API_KEY"
            return "AI_GATEWAY_API_KEY"
        provider = self.llm_model.split("/", 1)[0].lower()
        return {
            "openai": "OPENAI_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
            "openrouter": "OPENROUTER_API_KEY",
            "groq": "GROQ_API_KEY",
            "google": "GOOGLE_API_KEY",
            "gemini": "GEMINI_API_KEY",
            "mistral": "MISTRAL_API_KEY",
            "deepseek": "DEEPSEEK_API_KEY",
            "azure": "AZURE_API_KEY",
            "bedrock": "AWS_ACCESS_KEY_ID",
            "ollama": None,  # local, no key
        }.get(provider)

    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings