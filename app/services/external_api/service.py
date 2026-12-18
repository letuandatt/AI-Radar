"""Single-operation accounting. The injected client owns the entire retry budget."""

import logging
from threading import Lock
from uuid import uuid4

from app.core.run_metrics import RunMetrics
from app.integrations.external.client import ExternalAPIClient, ExternalAPIResponse
from app.integrations.external.errors import ExternalAPIError

from .models import ExternalAPIRequest, ExternalAPIResult, T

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

    def request(
        self, request: ExternalAPIRequest, *, _defer_success: bool = False
    ) -> ExternalAPIResponse:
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
        if not _defer_success:
            self._record(request, result)
        return result

    def request_validated(
        self, request: ExternalAPIRequest, schema: type[T]
    ) -> ExternalAPIResult[T]:
        config = self.client.config
        try:
            op = config.operation(request.operation)
        except ValueError:
            op = None
        if op is None or op.response is None or op.response is not schema:
            error = ExternalAPIError("invalid_request" if config.enabled else "disabled")
            error.request_id = str(uuid4())
            self._record(request, error)
            raise error
        response = self.request(request, _defer_success=True)
        try:
            data = schema.model_validate(response.data, strict=True, extra="forbid")
        except Exception:
            error = ExternalAPIError(
                "invalid_response", status_code=response.status_code, unknown=op.method == "POST"
            )
            error.attempts = response.attempts
            error.request_id = response.request_id
            error.latency_ms = response.latency_ms
            self._record(request, error)
        else:
            self._record(request, response)
            return ExternalAPIResult(
                data=data,
                status_code=response.status_code,
                attempts=response.attempts,
                latency_ms=response.latency_ms,
                request_id=response.request_id,
            )
        raise error

    def request_json(self, request: ExternalAPIRequest, schema: type[T]) -> T:
        return self.request_validated(request, schema).data
