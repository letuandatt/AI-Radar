"""Safe operation diagnostics with no raw request, response or provider error."""


class ExternalAPIError(RuntimeError):
    def __init__(
        self,
        code: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
        unknown: bool = False,
        retry_after: float | None = None,
    ):
        super().__init__(code)
        self.code = code
        self.status_code = status_code
        self.unknown = unknown
        self.retryable = retryable and not unknown
        self.retry_after = retry_after
        self.attempts = 0
        self.request_id = ""
        self.latency_ms = 0.0


class ExternalAPIDisabledError(ExternalAPIError):
    def __init__(self) -> None:
        super().__init__("disabled")
