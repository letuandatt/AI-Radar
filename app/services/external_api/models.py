from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field


class ExternalAPIRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, strict=True, frozen=True)
    operation: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    params: dict[str, str] = Field(default_factory=dict, max_length=20, repr=False)
    json_body: dict[str, Any] | None = Field(default=None, repr=False)
    idempotency_key: str | None = Field(
        default=None, min_length=1, max_length=128, pattern=r"^[!-~]+$", repr=False
    )


T = TypeVar("T", bound=BaseModel)


class ExternalAPIResult(BaseModel, Generic[T]):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    data: T = Field(repr=False)
    status_code: int
    latency_ms: float = Field(ge=0)
    attempts: int = Field(ge=1)
    request_id: str
