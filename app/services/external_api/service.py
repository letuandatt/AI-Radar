"""Single-operation accounting. The injected client owns the entire retry budget."""

import logging
from threading import Lock

from app.core.run_metrics import RunMetrics
from app.integrations.external.client import ExternalAPIClient, ExternalAPIResponse
from app.integrations.external.errors import ExternalAPIError

from .models import ExternalAPIRequest

logger = logging.getLogger(__name__)


class ExternalAPIService:
    def __init__(self, client: ExternalAPIClient, *, metrics: RunMetrics | None = None):
        self.client = client
        self.metrics = metrics
        self._lock = Lock()

    def _record(
        self, request: ExternalAPIRequest, outcome: ExternalAPIResponse | ExternalAPIError
    ) -> None:
        failed = isinstance(outcome, ExternalAPIError)
        approved = (
            request.operation in self.client.config.allowed_operations
            and self.client.config.enabled
        )
        logger.info(
            "external request_id=%s operation=%s host=%s status=%s "
            "attempts=%d latency_ms=%.2f error_code=%s",
            outcome.request_id,
            request.operation if approved else "-",
            self.client.config.host if approved else "-",
            outcome.status_code,
            outcome.attempts,
            outcome.latency_ms,
            outcome.code if isinstance(outcome, ExternalAPIError) else "-",
        )
        if self.metrics:
            with self._lock:
                for key, delta in [
                    ("requests", 1),
                    ("errors", int(failed)),
                    ("attempts", outcome.attempts),
                ]:
                    name = "external_api_" + key
                    self.metrics.metrics[name] = self.metrics.metrics.get(name, 0) + delta

    def request(self, request: ExternalAPIRequest) -> ExternalAPIResponse:
        try:
            result = self.client.request(
                request.operation,
                params=request.params,
                json_body=request.json_body,
                idempotency_key=request.idempotency_key,
            )
        except ExternalAPIError as exc:
            self._record(request, exc)
            raise
        self._record(request, result)
        return result
