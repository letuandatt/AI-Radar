"""Validated contracts for the synchronous LLM gateway."""

from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.config.settings import DEFAULT_LLM_MAX_PROMPT_TOKENS, LLMProviderName

RequestType = Literal["chat", "structured_chat"]


class LLMGatewayConfig(BaseModel):
    """Gateway policy independent of provider selection and daily limits."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    max_prompt_tokens: int = Field(default=DEFAULT_LLM_MAX_PROMPT_TOKENS, gt=0, strict=True)


class LLMRequest(BaseModel):
    """A prompt and private caller metadata for one logical request."""

    model_config = ConfigDict(
        extra="forbid", hide_input_in_errors=True, revalidate_instances="always", strict=True
    )

    prompt: str = Field(min_length=1, max_length=200_000, repr=False)
    request_type: RequestType = "chat"
    schema_name: str | None = Field(default=None, max_length=128)
    idempotency_key: str | None = Field(default=None, max_length=128, repr=False)
    metadata: dict[str, str] = Field(default_factory=dict, max_length=16, repr=False)

    @field_validator("metadata", mode="before")
    @classmethod
    def validate_metadata(cls, value: object) -> object:
        """Check private fields without putting their keys into error locations."""
        if not isinstance(value, dict) or len(value) > 16:
            raise ValueError("Invalid metadata")
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > 64:
                raise ValueError("Invalid metadata key")
            if not isinstance(item, str) or len(item) > 256:
                raise ValueError("Invalid metadata value")
        return value


class LLMUsage(BaseModel):
    """Usage attributed to one logical request, including its fallback attempts."""

    model_config = ConfigDict(allow_inf_nan=False, hide_input_in_errors=True)
    tokens_in: int = Field(ge=0)
    tokens_out: int = Field(ge=0)
    cost_usd: float = Field(ge=0)
    estimated: bool = False


class LLMResponse(BaseModel):
    """One text or structured response with a private payload and UTC timestamp."""

    model_config = ConfigDict(allow_inf_nan=False, hide_input_in_errors=True)
    request_id: str
    request_type: RequestType
    text: str = Field(repr=False)
    data: dict[str, Any] | None = Field(default=None, repr=False)
    usage: LLMUsage
    latency_ms: float = Field(ge=0)
    created_at: AwareDatetime


class LLMStatus(BaseModel):
    """Live main-chain policy and process-local daily counters, without credentials."""

    primary_provider: LLMProviderName
    fallback_providers: list[LLMProviderName]
    models: dict[LLMProviderName, str]
    budget: dict[str, float | int]
    rate_limit_rpm: float
    max_concurrent: int = Field(description="Per analysis batch, not a global HTTP limit.")
    max_prompt_tokens: int = Field(description="Estimated input limit for gateway callers only.")


class LLMUsageSummary(BaseModel):
    """Logical requests and individual attempts in a rolling UTC window."""

    period_days: int = Field(ge=1, le=30)
    requests: int
    attempts: int
    estimated_attempts: int
    tokens_in: int
    tokens_out: int
    cost_usd: float = Field(description="Sum of available costs. Unmetered calls may be missing.")
    errors: int
    by_provider: dict[LLMProviderName, int]
