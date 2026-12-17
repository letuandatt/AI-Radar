"""Public interface for validated, request-scoped LLM calls."""

from app.config.settings import Settings
from app.core.exceptions import LLMRequestError
from app.integrations.llm.provider_chain import LLMProviderChain
from app.services.llm_gateway.gateway import LLMGateway
from app.services.llm_gateway.models import (
    LLMGatewayConfig,
    LLMRequest,
    LLMResponse,
    LLMStatus,
    LLMUsage,
    LLMUsageSummary,
)

__all__ = [
    "LLMGateway",
    "LLMGatewayConfig",
    "LLMRequest",
    "LLMRequestError",
    "LLMResponse",
    "LLMUsage",
    "LLMStatus",
    "LLMUsageSummary",
    "read_llm_status",
    "create_llm_gateway",
]


def create_llm_gateway(settings: Settings, chain: LLMProviderChain) -> LLMGateway:
    """Wrap the existing chain without rebuilding clients or changing legacy callers."""
    return LLMGateway(chain, LLMGatewayConfig(max_prompt_tokens=settings.llm_max_prompt_tokens))


def read_llm_status(settings: Settings, chain: LLMProviderChain) -> LLMStatus:
    """Read current counters without calling a model or exposing unrelated settings."""
    tracker = chain.cost_tracker
    if tracker is None:
        raise RuntimeError("Main LLM budget unavailable")
    models = {"ollama": settings.ollama_model, "groq": settings.groq_model}
    snapshot = tracker.snapshot()
    return LLMStatus(
        primary_provider=settings.llm_primary_provider,
        fallback_providers=settings.llm_fallback_providers,
        models={name: models[name] for name in settings.provider_order},
        budget={key: snapshot[key] for key in ("requests_today", "tokens_today", "current_cost")},
        rate_limit_rpm=settings.llm_rate_limit_rpm,
        max_concurrent=settings.llm_max_concurrent,
        max_prompt_tokens=settings.llm_max_prompt_tokens,
    )
