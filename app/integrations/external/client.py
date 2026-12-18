"""Bounded one-origin HTTP. Raw transport avoids automatic cookies and URL logging."""

import asyncio
import json
import re
from collections.abc import Callable
from ipaddress import ip_address
from time import monotonic, sleep
from typing import Any
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.integrations.retry import retry_delay

from .config import ExternalAPIConfig
from .errors import ExternalAPIDisabledError, ExternalAPIError
from .operations import Operation


class ExternalAPIResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    request_id: str
    status_code: int
    data: dict[str, Any] | list[Any] | None = Field(repr=False)
    latency_ms: float = Field(ge=0)
    attempts: int = Field(ge=1)


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Ambiguous JSON")
    return obj


def _public(address: str | None) -> str:
    if not address:
        raise ValueError("No approved connection target")
    ip = ip_address(address)
    if not ip.is_global or ip.is_multicast or ip.is_reserved or "%" in address:
        raise ValueError("Invalid connection target")
    return str(ip)


class ExternalAPIClient:
    def __init__(
        self,
        config: ExternalAPIConfig,
        *,
        transport: httpx.MockTransport | None = None,
        clock: Callable[[], float] = monotonic,
        pause: Callable[[float], None] = sleep,
    ):
        self.config = config
        self._mock = transport
        self.clock = clock
        self.pause = pause

    def _prepare(
        self,
        op: Operation,
        params: dict[str, str] | None,
        body: dict[str, Any] | None,
        key: str | None,
        request_id: str,
    ) -> httpx.Request:
        values = {} if params is None else params
        if (
            not isinstance(values, dict)
            or len(values) > 20
            or any(
                not isinstance(k, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", k)
                or not isinstance(v, str)
                or len(v.encode()) > 1024
                for k, v in values.items()
            )
        ):
            raise ValueError
        op.params.model_validate(values, strict=True, extra="forbid")
        payload = b""
        if op.body is not None:
            op.body.model_validate(body, strict=True, extra="forbid")
            payload = json.dumps(
                body, allow_nan=False, separators=(",", ":"), ensure_ascii=False
            ).encode()
            if len(payload) > 262144:
                raise ValueError
        elif body is not None:
            raise ValueError
        if key is not None and not re.fullmatch(r"[!-~]{1,128}", key):
            raise ValueError
        req = httpx.Request(
            op.method,
            self.config.base_url.rstrip("/") + op.path,
            params=values,
            content=payload,
            headers={"Accept-Encoding": "identity", "X-Request-ID": request_id},
        )
        url = req.url
        if (
            url.scheme != "https"
            or url.host != op.host
            or url.port not in (None, 443)
            or url.raw_path.split(b"?")[0] != op.path.encode()
            or req.method != op.method
            or url.userinfo
            or url.fragment
            or len(url.query) > 8192
        ):
            raise ValueError
        if not self._mock:
            # Pin the actual socket destination. Original Host and TLS name stay intact.
            req.url = url.copy_with(host=_public(op.address))
            req.extensions["sni_hostname"] = op.host
        if op.auth == "bearer":
            req.headers["Authorization"] = "Bearer " + self.config.auth_token.get_secret_value()
        if op.body:
            req.headers["Content-Type"] = "application/json"
        if op.idempotent and key:
            req.headers["Idempotency-Key"] = key
        return req

    async def _read(self, response: httpx.Response, op: Operation, deadline: float) -> Any:
        status = response.status_code
        limit = self.config.max_response_bytes
        headers = response.headers
        if status not in (200, 201, 204):
            raise ExternalAPIError(
                "http_error",
                retryable=status in (429, 500, 502, 503, 504),
                retry_after=retry_delay(headers.get("retry-after", "").strip()),
                status_code=status,
                unknown=op.method == "POST" and (status >= 500 or status < 400 or status == 408),
            )
        try:
            size = headers.get("content-length")
            if size is not None and (not re.fullmatch("[0-9]+", size) or int(size) > limit):
                raise ValueError
            if headers.get("content-encoding", "identity").lower() != "identity":
                raise ValueError
            body = bytearray()
            if response.is_stream_consumed:
                body.extend(response.content)
            else:
                async for chunk in response.aiter_raw():
                    if self.clock() >= deadline:
                        raise TimeoutError
                    if len(body) + len(chunk) > limit:
                        raise ValueError
                    body.extend(chunk)
            if len(body) > limit or (size is not None and len(body) != int(size)):
                raise ValueError
            if status == 204 and op.response is None and not body:
                return None
            if (
                status == 204
                or not op.response
                or headers.get("content-type", "").split(";")[0].strip().lower()
                != "application/json"
            ):
                raise ValueError
            data = json.loads(body.decode(), object_pairs_hook=_unique)
            if not isinstance(data, (dict, list)):
                raise ValueError
            json.dumps(data, allow_nan=False, ensure_ascii=False).encode()
            return data
        except (ValueError, RecursionError):
            pass
        raise ExternalAPIError("invalid_response", status_code=status, unknown=op.method == "POST")

    async def _exchange(
        self, req: httpx.Request, op: Operation, deadline: float
    ) -> tuple[int, Any]:
        remaining = deadline - self.clock()
        req.extensions["timeout"] = httpx.Timeout(remaining).as_dict()
        response = None
        try:
            async with (
                asyncio.timeout(remaining),
                self._mock
                or httpx.AsyncHTTPTransport(verify=True, trust_env=False, retries=0) as transport,
            ):
                response = await transport.handle_async_request(req)
                try:
                    return response.status_code, await self._read(response, op, deadline)
                finally:
                    await response.aclose()

        except (TimeoutError, httpx.TransportError):
            if response is None:
                raise
        raise ExternalAPIError(
            "transport_error",
            status_code=response.status_code,
            unknown=op.method == "POST",
            retryable=op.method == "GET",
        )

    def _attempt(self, req: httpx.Request, op: Operation, deadline: float) -> tuple[int, Any]:
        post = op.method == "POST"
        try:
            status, data = asyncio.run(self._exchange(req, op, deadline))
            if self.clock() >= deadline:
                raise TimeoutError
            return status, data
        except (httpx.ConnectTimeout, httpx.PoolTimeout, httpx.ConnectError):
            error = ExternalAPIError("connect", retryable=True)
        except (httpx.TransportError, TimeoutError):
            error = ExternalAPIError("transport_error", unknown=post, retryable=not post)
        except ExternalAPIError:
            raise
        except Exception:
            error = ExternalAPIError("unconfirmed", unknown=post)
        raise error

    def request(
        self,
        operation: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> ExternalAPIResponse:
        request_id = str(uuid4())
        start = self.clock()
        deadline = start + self.config.timeout
        attempts = 0
        uncertain = False
        error: ExternalAPIError
        try:
            if not self.config.enabled:
                raise ExternalAPIDisabledError()
            op = self.config.operation(operation)
            req = self._prepare(op, params, json_body, idempotency_key, request_id)
        except ExternalAPIError as exc:
            error = exc
        except Exception:
            error = ExternalAPIError("invalid_request")
        else:
            while True:
                if self.clock() >= deadline:
                    if not attempts:
                        error = ExternalAPIError("deadline")
                    break
                attempts += 1
                try:
                    status, data = self._attempt(req, op, deadline)
                except ExternalAPIError as exc:
                    error = exc
                else:
                    return ExternalAPIResponse(
                        request_id=request_id,
                        status_code=status,
                        data=data,
                        attempts=attempts,
                        latency_ms=(self.clock() - start) * 1000,
                    )
                uncertain |= error.unknown
                protected = (
                    op.idempotent
                    and bool(idempotency_key)
                    and error.status_code in (500, 502, 503, 504)
                )
                if not op.retry or not (error.retryable or protected):
                    error.retryable = False
                    break
                if attempts >= self.config.max_attempts:
                    break
                wait = max(float(2 ** (attempts - 1)), error.retry_after or 0)
                if wait > 30 or self.clock() + wait >= deadline:
                    error.code = "retry_deferred"
                    break
                self.pause(wait)
        if uncertain:
            error.unknown = True
            error.retryable = False
        error.request_id = request_id
        error.attempts = attempts
        error.latency_ms = (self.clock() - start) * 1000
        raise error from None
