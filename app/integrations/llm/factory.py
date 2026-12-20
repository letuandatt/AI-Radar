"""LLM Provider Factory - creates providers from settings."""

from pathlib import Path

from pydantic import SecretStr

from app.config.settings import LLMConfig, LLMProviderName
from app.core.cost_tracker import CostTracker
from app.core.logger import get_logger
from app.core.rate_limiter import TokenBucket
from app.integrations.llm.groq_provider import GroqProvider
from app.integrations.llm.logger import LLMLogger
from app.integrations.llm.ollama_provider import OllamaProvider
from app.integrations.llm.provider import LLMProvider
from app.integrations.llm.provider_chain import LLMProviderChain

logger = get_logger(__name__)


class LLMProviderFactory:
    """Factory for creating LLM provider chains from settings."""

    @staticmethod
    def create_groq_view(
        shared_chain: LLMProviderChain, model_name: str, api_key: SecretStr
    ) -> LLMProviderChain:
        """Create an API-only view while retaining shared budget and rate limits."""
        provider = GroqProvider(
            model_name=model_name,
            api_key=api_key,
            cost_tracker=shared_chain.cost_tracker,
            logger=shared_chain.usage_logger,
        )
        return shared_chain.with_provider(provider)

    @staticmethod
    def create(
        primary_provider: LLMProviderName = "ollama",
        fallback_providers: list[LLMProviderName] | None = None,
        db_path: Path | None = None,
        daily_budget_usd: float = 10.0,
        alert_percent: float = 0.8,
        ollama_model: str = "qwen3:4b",
        groq_model: str = "qwen/qwen3.8-27b",
        groq_api_key: SecretStr = SecretStr(""),
        rate_limit_rpm: float | None = None,
        rate_limit_wait_timeout: float = 30.0,
        daily_token_limit: int | None = None,
        daily_request_limit: int | None = None,
        ollama_base_url: str = "http://localhost:11434",
    ) -> LLMProviderChain:
        """
        Create an LLM provider chain.

        Args:
            primary_provider: Primary provider name (ollama or groq).
            fallback_providers: At most one distinct fallback provider.
            db_path: Path to SQLite database for LLM logging.
            daily_budget_usd: Daily budget in USD.
            alert_percent: Alert threshold percentage.
            ollama_model: Ollama model name.
            groq_model: Groq model name.
            groq_api_key: Groq API key.
            rate_limit_rpm: Chain-level rate limit in requests per minute
                (0/None disables the limiter).
            rate_limit_wait_timeout: Max seconds to wait for a rate limiter token.
            daily_token_limit: Optional pre-request daily token limit.
            daily_request_limit: Optional pre-request daily request limit.

        Returns:
            LLMProviderChain configured with requested providers.
        """
        config = LLMConfig(
            llm_primary_provider=primary_provider,
            llm_fallback_providers=[] if fallback_providers is None else fallback_providers,
            ollama_model=ollama_model,
            groq_model=groq_model,
            groq_api_key=groq_api_key,
        )

        cost_tracker = CostTracker(
            daily_budget_usd=daily_budget_usd,
            alert_percent=alert_percent,
            daily_token_limit=daily_token_limit,
            daily_request_limit=daily_request_limit,
        )

        llm_logger = None
        if db_path:
            llm_logger = LLMLogger(db_path)

        rate_limiter: TokenBucket | None = None
        if rate_limit_rpm and rate_limit_rpm > 0:
            rate_per_second = rate_limit_rpm / 60.0
            rate_limiter = TokenBucket(
                rate=rate_per_second,
                capacity=max(1.0, rate_per_second),
            )

        providers: list[LLMProvider] = []

        for provider_name in config.provider_order:
            if provider_name == "ollama":
                providers.append(
                    OllamaProvider(
                        model_name=config.ollama_model,
                        base_url=ollama_base_url,
                        cost_tracker=cost_tracker,
                        logger=llm_logger,
                    )
                )
            else:
                providers.append(
                    GroqProvider(
                        model_name=config.groq_model,
                        api_key=config.groq_api_key,
                        cost_tracker=cost_tracker,
                        logger=llm_logger,
                    )
                )

        logger.info(
            "LLMProviderFactory: Created chain with %d providers: %s",
            len(providers),
            [p.get_provider_name() for p in providers],
        )

        return LLMProviderChain(
            providers,
            rate_limiter=rate_limiter,
            rate_limit_wait_timeout=rate_limit_wait_timeout,
            cost_tracker=cost_tracker,
            usage_logger=llm_logger,
        )
