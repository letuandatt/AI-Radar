"""Pure ASGI timing covers response bodies, including disconnected streams."""

from time import monotonic

from starlette.routing import compile_path
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.metrics import AUTH_ACTIONS, TEMPLATES, MetricsRegistry, active

PATTERNS = [(path, compile_path(path)[0]) for path in TEMPLATES]


class Monitoring:
    def __init__(self, app: ASGIApp, registry: MetricsRegistry):
        self.app = app
        self.registry = registry

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        collect = (
            path != "/api/v1/metrics"
            and path != "/_internal/live"
            and not path.startswith("/assets/")
        )
        template = next((p for p, rx in PATTERNS if rx.fullmatch(path)), "other")
        start = monotonic()
        status = 500
        token = active.set(self.registry)

        async def emit(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, emit)
        finally:
            active.reset(token)
            if collect:
                self.record(scope["method"], template, status, monotonic() - start)

    def record(self, method: str, path: str, status: int, duration: float) -> None:
        labels = {"method": method, "path_template": path}
        self.registry.increment("http_requests_total", dict(labels, status=str(status)))
        self.registry.observe("http_request_duration_seconds", duration, labels)
        if status in (401, 403):
            reason = "authentication" if status == 401 else "permission"
            self.registry.increment("access_denied_total", dict(reason=reason, status=str(status)))
        if status == 429:
            self.registry.increment("rate_limit_total", dict(operation=path))
        if path.startswith("/api/v1/auth/") and path.split("/")[-1] in AUTH_ACTIONS:
            outcome = "success" if status < 400 else "denied" if status < 500 else "failed"
            self.registry.increment(
                "auth_events_total", dict(action=path.split("/")[-1], outcome=outcome)
            )
