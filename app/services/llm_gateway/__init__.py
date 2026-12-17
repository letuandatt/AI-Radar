"""Public interface for validated, request-scoped LLM calls."""

from app.config.settings import Settings
from app.core.exceptions import LLMRequestError
from app.integrations.llm.provider_chain import LLMProviderChain
from app.services.llm_gateway.gateway import LLMGateway
from app.services.llm_gateway.models import LLMGatewayConfig, LLMRequest, LLMResponse, LLMUsage

__all__ = [
    "LLMGateway",
    "LLMGatewayConfig",
    "LLMRequest",
    "LLMRequestError",
    "LLMResponse",
    "LLMUsage",
    "create_llm_gateway",
]


def create_llm_gateway(settings: Settings, chain: LLMProviderChain) -> LLMGateway:
    """Wrap the existing chain without rebuilding clients or changing legacy callers."""
    return LLMGateway(chain, LLMGatewayConfig(max_prompt_tokens=settings.llm_max_prompt_tokens))
