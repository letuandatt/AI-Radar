"""Token usage extraction shared by LLM providers."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import uuid4


@dataclass
class RequestUsage:
    """Per-request totals, independent of the shared daily cost tracker."""

    request_id: str
    attempts: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    estimated: bool = False

    def record(
        self, tokens_in: int, tokens_out: int, cost_usd: float, *, estimated: bool = False
    ) -> None:
        """Accumulate one attempt without charging the provider budget again."""
        self.attempts += 1
        self.tokens_in += tokens_in
        self.tokens_out += tokens_out
        self.cost_usd += cost_usd
        self.estimated |= estimated


_current_usage: ContextVar[RequestUsage | None] = ContextVar("llm_request_usage", default=None)


def current_request_usage() -> RequestUsage | None:
    """Return the active request's collector, if the caller opened a scope."""
    return _current_usage.get()


@contextmanager
def request_scope() -> Iterator[RequestUsage]:
    """Isolate each logical call and restore the outer context even on failure."""
    usage = RequestUsage(request_id=str(uuid4()))
    token = _current_usage.set(usage)
    try:
        yield usage
    finally:
        _current_usage.reset(token)


def read_usage(raw_message: object) -> tuple[int, int]:
    """Return (tokens_in, tokens_out) from a raw message's usage_metadata.

    Returns (0, 0) when the message carries no usage information.
    """
    usage = getattr(raw_message, "usage_metadata", None) or {}
    return int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))


def estimate_tokens(prompt: str, response_text: str) -> tuple[int, int]:
    """Rough token estimate (~4 chars per token) when the provider reports no usage.

    Estimates are flagged via ``tokens_estimated`` in LLMLogger so queried
    costs can be distinguished from metered ones.
    """
    return max(1, len(prompt) // 4), max(1, len(response_text) // 4)
