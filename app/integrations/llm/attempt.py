"""Meter a single SDK invocation inside the adapter's existing retry boundary."""

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TypeVar

from app.core.circuit_breaker import CircuitBreaker, CircuitBreakerOpenError
from app.core.cost_tracker import CostTracker
from app.core.logger import get_logger
from app.integrations.llm.error_taxonomy import classify_llm_error
from app.integrations.llm.logger import SAFE_ERRORS, LLMLogger
from app.integrations.llm.usage import RequestUsage, ensure_request_scope, estimate_tokens

logger = get_logger(__name__)
T = TypeVar("T")

# HTTP diagnostics can include request bodies, query strings and auth headers.
# Filter only the active LLM context, leaving other HTTP users unaffected.
_in_sdk = ContextVar("llm_sdk_call", default=False)
for _name in (
    "httpx",
    "httpcore",
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.connection",
    "httpcore.proxy",
    "groq",
    "groq._base_client",
    "groq._response",
    "ollama",
    "ollama._client",
    "langchain_groq.chat_models",
    "langchain_ollama.chat_models",
):
    get_logger(_name).addFilter(lambda record: not _in_sdk.get())


def invoke_sdk(invoke: Callable[[str], T], prompt: str) -> T:
    """Classify transport failures without forwarding raw SDK diagnostics."""
    token = _in_sdk.set(True)
    try:
        return invoke(prompt)
    except CircuitBreakerOpenError:
        raise
    except Exception as exc:
        raise classify_llm_error(exc) from None
    finally:
        _in_sdk.reset(token)


@dataclass
class Attempt:
    """Ephemeral SDK response, never passed to a storage callback."""

    raw: object | None = field(default=None, repr=False)
    text: str | None = field(default=None, repr=False)

    def counts(self, prompt: str) -> tuple[int, int, bool]:
        """Estimate only missing fields. A failed call without output has no output tokens."""
        metadata = getattr(self.raw, "usage_metadata", None)
        if not isinstance(metadata, dict):
            metadata = {}
        output = self.text
        if output is None:
            content = getattr(self.raw, "content", None)
            output = content if isinstance(content, str) else None
        estimated_in, estimated_out = estimate_tokens(prompt, output or "")
        incoming, outgoing = metadata.get("input_tokens"), metadata.get("output_tokens")
        estimated = False
        if type(incoming) is not int or incoming < 0 or (not incoming and prompt):
            incoming = estimated_in
            estimated = True
        if type(outgoing) is not int or outgoing < 0 or (not outgoing and output):
            outgoing = estimated_out if output else 0
            estimated = True
        return incoming, outgoing, estimated


def _save(
    sink: LLMLogger,
    usage: RequestUsage,
    provider: str,
    model: str,
    request_type: str,
    tokens_in: int,
    tokens_out: int,
    estimated: bool,
    cost: float | None,
    latency: float,
    error: str | None,
) -> None:
    """Keep storage and callback failures outside the adapter retry policy."""
    code = error if not error or error in SAFE_ERRORS else "ProviderError"
    try:
        saved = sink.log(
            provider=provider,
            model=model,
            request_type=request_type,
            request_id=usage.request_id,
            attempt_no=usage.attempts,
            prompt=None,
            response=None,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            tokens_estimated=estimated,
            cost_usd=cost,
            latency_ms=latency,
            status="error" if error else "success",
            error_type=code,
        )
        if saved is False:
            usage.estimated = True
    except Exception:
        usage.estimated = True
        logger.warning("LLM usage callback unavailable")


@contextmanager
def measure_attempt(
    provider: str,
    model: str,
    request_type: str,
    prompt: str,
    tracker: CostTracker | None,
    sink: LLMLogger | None,
    breaker: CircuitBreaker,
    price: Callable[[int, int], float],
    started: float,
) -> Iterator[Attempt]:
    """Count one transport attempt and keep telemetry failures outside retries."""
    attempt = Attempt()
    with ensure_request_scope() as usage:
        error = None
        try:
            yield attempt
        except Exception as exc:
            error = type(exc).__name__
            breaker.record_failure()
            raise
        finally:
            latency = (time.monotonic() - started) * 1000
            tokens_in, tokens_out, estimated = attempt.counts(prompt)
            # For an unanswered remote call there is no evidence of billing.
            cost = (
                None
                if provider == "groq" and attempt.raw is None and error
                else price(tokens_in, tokens_out)
            )
            try:
                usage.record(
                    tokens_in, tokens_out, cost or 0.0, estimated=estimated or cost is None
                )
            except Exception:
                usage.estimated = True
                logger.warning("LLM usage collection unavailable")
            try:
                if (
                    tracker is not None
                    and cost is not None
                    and (not error or attempt.raw is not None)
                ):
                    tracker.track(provider, model, tokens_in, tokens_out, cost)
            except Exception as exc:
                if not error:
                    error = type(exc).__name__
                    raise
                logger.warning("LLM budget reconciliation failed after provider error")
                usage.estimated = True
            finally:
                if sink is not None:
                    _save(
                        sink,
                        usage,
                        provider,
                        model,
                        request_type,
                        tokens_in,
                        tokens_out,
                        estimated,
                        cost,
                        latency,
                        error,
                    )
        breaker.record_success()
