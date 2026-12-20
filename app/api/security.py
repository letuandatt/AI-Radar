"""HTTP boundary: explicit origins, authentication, size limits and safe errors."""

import base64
import binascii
import hmac

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.account_boundary import AccountBoundary
from app.api.config import WebConfig
from app.api.dependencies import CALLBACKS


class SecurityBoundary:
    """Protect all application paths, including docs; callbacks own their credentials."""

    def __init__(
        self, app: ASGIApp, config: WebConfig, accounts: AccountBoundary | None = None
    ) -> None:
        self.accounts = accounts
        self.app, self.config = app, config

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        path = scope["path"]
        origin = headers.get(b"origin", b"").decode("latin1")
        callback = (scope["method"], path) in CALLBACKS
        if self.config.auth_mode == "accounts" and not callback:
            if not self.accounts:
                await JSONResponse({"detail": "Unavailable"}, 503)(scope, receive, send)
                return
            failure = await self.accounts.validate(Request(scope))
            if failure:
                await failure(scope, receive, send)
                return
        elif path.startswith("/api/v1/auth/") and path != "/api/v1/auth/session":
            await JSONResponse({"detail": "Accounts disabled"}, 403)(scope, receive, send)
            return
        # Browsers must present a configured origin (or a true same-origin request).
        host = headers.get(b"host", b"").decode("latin1")
        same_origin = f"{scope['scheme']}://{host}"
        if not callback and origin and origin not in {*self.config.origins, same_origin}:
            await JSONResponse({"detail": "Origin not allowed"}, 403)(scope, receive, send)
            return
        if not callback and headers.get(b"sec-fetch-site") == b"cross-site":
            if origin not in self.config.origins:
                await JSONResponse({"detail": "Cross-site request denied"}, 403)(
                    scope, receive, send
                )
                return
        if self.config.username and not callback:
            provided = headers.get(b"authorization", b"")
            expected = f"{self.config.username}:{self.config.password.get_secret_value()}".encode()
            try:
                scheme, encoded = provided.split(b" ", 1)
                valid = scheme.lower() == b"basic" and hmac.compare_digest(
                    base64.b64decode(encoded, validate=True), expected
                )
            except (ValueError, binascii.Error):
                valid = False
            if not valid:
                await JSONResponse(
                    {"detail": "Authentication required"},
                    401,
                    headers={"WWW-Authenticate": 'Basic realm="AI-Radar", charset="UTF-8"'},
                )(scope, receive, send)
                return
        # Buffer only bounded request bodies; chunked requests have the same limit.
        messages, size = [], 0
        while True:
            message = await receive()
            messages.append(message)
            size += len(message.get("body", b""))
            if size > 65536:
                await JSONResponse({"detail": "Request too large"}, 413)(scope, receive, send)
                return
            if message["type"] == "http.disconnect" or not message.get("more_body", False):
                break
        index = 0

        async def replay():
            nonlocal index
            if index < len(messages):
                message = messages[index]
                index += 1
                return message
            return await receive()

        async def secure_send(message):
            if message["type"] == "http.response.start":
                message["headers"] = [
                    *message.get("headers", []),
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"x-frame-options", b"DENY"),
                ]
            await send(message)

        await self.app(scope, replay, secure_send)


class CallbackPrivacy:
    """Set no-store even on early host and request size failures."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != "/api/webhook/zalo":
            await self.app(scope, receive, send)
            return

        async def protect(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, protect)


class LocalLiveness:
    """One exact loopback probe outside browser/session processing. No public API aliases."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != "/_internal/live":
            await self.app(scope, receive, send)
            return
        headers = scope["headers"]
        client = scope.get("client")
        allowed = (
            client
            and client[0] == "127.0.0.1"
            and scope["method"] == "GET"
            and scope.get("raw_path") == b"/_internal/live"
            and not scope.get("query_string")
            and [v for k, v in headers if k == b"host"] == [b"127.0.0.1:8000"]
            and not any(
                k in (b"forwarded", b"origin") or k.startswith(b"x-forwarded-") for k, _ in headers
            )
        )
        response = JSONResponse(
            {"status": "ok"} if allowed else {"detail": "Not found"},
            200 if allowed else 404,
            headers={"Cache-Control": "no-store"},
        )
        await response(scope, receive, send)
