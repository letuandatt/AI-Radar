"""Bounded process-local metrics. No samples, external batch replay or request content."""

import math
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from datetime import UTC, datetime
from functools import wraps
from inspect import signature
from threading import Lock
from time import monotonic
from typing import Any

from app.services.identity.policy import POLICY

BUCKETS = (0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)
AUTH_ACTIONS = (
    "login",
    "logout",
    "logout-all",
    "register",
    "verify-email",
    "forgot-password",
    "reset-password",
    "session",
)
TEMPLATES = sorted(
    {"/api/v1" + p for _, p in POLICY}
    | {"/api/v1/auth/" + a for a in AUTH_ACTIONS}
    | {"/api/webhook/zalo", "/api/webhook/brevo", "/api/email/unsubscribe"}
)
METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS")
STATUS = "200 201 202 204 304 307 400 401 403 404 405 409 413 415 422 429 500 502 503 504".split()
RESULT = ("success", "failed", "timeout", "cancelled", "partial", "unknown")
KINDS = ("knowledge_update", "analysis", "digest", "acquisition_pipeline")
SEARCH = ("keyword", "vector", "hybrid")
LLM = ("chat", "structured_chat")
SCHEMA: dict[str, tuple[str, dict[str, Any]]] = {
    "http_requests_total": (
        "counters",
        dict(method=METHODS, path_template=TEMPLATES, status=STATUS),
    ),
    "http_request_duration_seconds": ("histograms", dict(method=METHODS, path_template=TEMPLATES)),
    "retrieval_requests_total": ("counters", dict(method=SEARCH, status=RESULT)),
    "retrieval_duration_seconds": ("histograms", dict(method=SEARCH)),
    "llm_requests_total": ("counters", dict(request_type=LLM, status=RESULT)),
    "llm_tokens_total": ("counters", dict(direction=("in", "out"))),
    "llm_request_duration_seconds": ("histograms", dict(request_type=LLM)),
    "pipeline_runs_total": ("counters", dict(kind=KINDS, status=RESULT)),
    "pipeline_duration_seconds": ("histograms", dict(kind=KINDS)),
    "notification_deliveries_total": (
        "counters",
        dict(
            channel=("log", "zalo", "email"),
            status=("sending", "accepted", "failed", "unknown", "skipped", "not_configured"),
        ),
    ),
    "repository_items": ("gauges", {}),
    "scheduler_last_run_timestamp": ("gauges", dict(job=KINDS)),
    "scheduler_last_success_timestamp": ("gauges", dict(job=KINDS)),
    "auth_events_total": (
        "counters",
        dict(action=AUTH_ACTIONS, outcome=("success", "denied", "failed")),
    ),
    "access_denied_total": (
        "counters",
        dict(reason=("authentication", "permission"), status=("401", "403")),
    ),
    "rate_limit_total": ("counters", dict(operation=TEMPLATES)),
    "account_mail_total": (
        "counters",
        dict(purpose=("register", "reset"), outcome=("sent", "blocked", "failed")),
    ),
    "security_audit_failures_total": ("counters", dict(operation=("write", "retention"))),
    "audit_retention_backlog": ("gauges", {}),
}


class MetricsRegistry:
    def __init__(self, max_series: int = 4096):
        if type(max_series) is not int or not 0 < max_series <= 65536:
            raise ValueError("Invalid series limit")
        self._lock = Lock()
        self._data: dict[str, dict[str, Any]] = {name: {} for name in SCHEMA}
        self.limits = {
            name: min(max_series, math.prod(len(set(values)) + 1 for values in labels.values()))
            for name, (_, labels) in SCHEMA.items()
        }

    def _record(self, name: str, kind: str, value: float, labels: Mapping[str, str] | None) -> None:
        if name not in SCHEMA or SCHEMA[name][0] != kind:
            raise ValueError("Undeclared metric or wrong type")
        if (
            type(value) not in (int, float)
            or value < 0
            or value > 1e100
            or not math.isfinite(value)
        ):
            return
        fields = SCHEMA[name][1]
        labels = labels or {}
        if len(labels) > 6 or set(labels) != set(fields):
            return
        parts = []
        for key in sorted(fields):
            v = labels[key]
            if type(v) is not str or len(v) > 64 or v not in fields[key]:
                v = "other"
            parts.append(f"{key}={v}")
        series = ",".join(parts)
        with self._lock:
            entries = self._data[name]
            if series not in entries and len(entries) >= self.limits[name]:
                return
            if kind == "counters":
                entries[series] = entries.get(series, 0) + value
            elif kind == "gauges":
                entries[series] = value
            else:
                if series not in entries:
                    entries[series] = dict(
                        count=0, sum=0.0, overflow=0, buckets={str(b): 0 for b in BUCKETS}
                    )
                hist = entries[series]
                hist["count"] += 1
                hist["sum"] += value
                hist["overflow"] += int(value > BUCKETS[-1])
                for b in BUCKETS:
                    if value <= b:
                        hist["buckets"][str(b)] += 1

    def increment(
        self, name: str, labels: Mapping[str, str] | None = None, amount: float = 1
    ) -> None:
        self._record(name, "counters", amount, labels)

    def observe(self, name: str, value: float, labels: Mapping[str, str] | None = None) -> None:
        self._record(name, "histograms", value, labels)

    def set_gauge(self, name: str, value: float, labels: Mapping[str, str] | None = None) -> None:
        self._record(name, "gauges", value, labels)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            result: dict[str, Any] = dict(
                generated_at=datetime.now(UTC).isoformat(),
                scope="process",
                counters={},
                histograms={},
                gauges={},
            )
            for name, values in self._data.items():
                if values:
                    result[SCHEMA[name][0]][name] = deepcopy(values)
            return result


PROCESS = MetricsRegistry()
active: ContextVar[MetricsRegistry] = ContextVar("metrics", default=PROCESS)


@contextmanager
def measure(group: str, labels: dict[str, str]) -> Iterator[None]:
    start = monotonic()
    outcome = "success"
    try:
        yield
    except BaseException as exc:
        outcome = (
            "timeout"
            if isinstance(exc, TimeoutError)
            else ("failed" if isinstance(exc, Exception) else "cancelled")
        )
        raise
    finally:
        registry = active.get()
        registry.increment(group + "_requests_total", dict(labels, status=outcome))
        duration = "llm_request" if group == "llm" else group
        registry.observe(duration + "_duration_seconds", monotonic() - start, labels)


def instrument_search[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    sig = signature(func)

    @wraps(func)
    def wrapped(*args, **kwargs):
        method = sig.bind(*args, **kwargs).arguments.get("method", "hybrid")
        with measure("retrieval", dict(method=method)):
            return func(*args, **kwargs)

    return wrapped


def audit_failures(func):
    @wraps(func)
    def wrapped(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception:
            active.get().increment("security_audit_failures_total", {"operation": "write"})
            raise

    return wrapped
