"""Fixed-origin OA calls. Retry decisions belong to the durable delivery store."""

import asyncio
import logging
from threading import Event
from typing import Any

import httpx

from app.integrations.email.brevo_client import retry_delay

from .credentials import ZaloCredentials, valid_id
from .webhook import MAX_BYTES, json_object

SEND = "https://openapi.zalo.me/v3.0/oa/message/cs"
INFO = "https://openapi.zalo.me/v2.0/oa/getoa"
logger = logging.getLogger(__name__)


class ZaloSendError(RuntimeError):
    def __init__(
        self,
        code: str,
        *,
        unknown: bool = False,
        retryable: bool = False,
        retry_after_seconds: float | None = None,
    ):
        self.code = code
        self.unknown = unknown
        self.retryable = retryable and not unknown
        self.retry_after_seconds = retry_after_seconds if self.retryable else None
        super().__init__(code)


class ZaloDeliveryValidator:
    @staticmethod
    def receipt(data: dict[str, Any], uid: str) -> str:
        receipt = data.get("message_id")
        if (
            not isinstance(receipt, str)
            or not 1 <= len(receipt) <= 256
            or any(c.isspace() or not c.isprintable() for c in receipt)
            or data.get("user_id", uid) != uid
        ):
            raise ZaloSendError("invalid_receipt", unknown=True)
        return receipt


class ZaloOAClient:
    def __init__(
        self, credentials: ZaloCredentials, *, transport: httpx.MockTransport | None = None
    ):
        self._credentials = credentials
        self._transport = transport
        self._stopped = Event()

    @property
    def available(self) -> bool:
        return not self._stopped.is_set() and bool(
            self._credentials.access_token.get_secret_value().strip()
        )

    async def _request(self, payload: dict[str, Any] | None, seconds: float) -> dict[str, Any]:
        token = self._credentials.access_token.get_secret_value()
        async with (
            asyncio.timeout(seconds),
            httpx.AsyncClient(
                transport=self._transport, trust_env=False, follow_redirects=False, timeout=seconds
            ) as client,
        ):
            async with client.stream(
                "GET" if payload is None else "POST",
                INFO if payload is None else SEND,
                headers={"access_token": token, "Accept-Encoding": "identity"},
                json=payload,
            ) as response:
                status = response.status_code
                if status in (400, 401, 403, 422):
                    raise ZaloSendError("authorization" if status in (401, 403) else "rejected")
                if status == 429:
                    raise ZaloSendError(
                        "rate_limited",
                        retryable=True,
                        retry_after_seconds=retry_delay(response.headers.get("Retry-After", "")),
                    )
                if (
                    not 200 <= status < 300
                    or response.headers.get("content-encoding", "identity") != "identity"
                ):
                    raise ZaloSendError("unconfirmed", unknown=True)
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > MAX_BYTES:
                        raise ZaloSendError("response_limit", unknown=True)
                    body.extend(chunk)
        result = json_object(bytes(body))
        code = result.get("error")
        if type(code) is int:
            if code == 0 and isinstance(result.get("data"), dict):
                return dict(result["data"])
            if code in (-216, -220, -223, -212, -219, -209):
                raise ZaloSendError("authorization")
            if code in (-200, -201, -204, -205, -210, -211, -213, -217, -218):
                raise ZaloSendError("rejected")
        raise ZaloSendError("unconfirmed", unknown=True)

    def _call(self, payload: dict[str, Any] | None) -> dict[str, Any]:
        if not self.available:
            raise ZaloSendError("unavailable")
        try:
            return asyncio.run(self._request(payload, 3 if payload is None else 20))
        except ZaloSendError as exc:
            if exc.code == "authorization":
                self._stopped.set()
                logger.warning("OA authorization unavailable. Check permissions and replace token.")
            raise
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            raise ZaloSendError("connect", retryable=True) from None
        except Exception:
            raise ZaloSendError("unconfirmed", unknown=True) from None

    def send_text(self, user_id: str, text: str, *, idempotency_key: str | None = None) -> str:
        """The attempt key is local only. OA does not deduplicate on it."""
        if (
            not valid_id(user_id)
            or not isinstance(text, str)
            or not text.strip()
            or len(text) > 2000
        ):
            raise ZaloSendError("invalid_message")
        data = self._call({"recipient": {"user_id": user_id}, "message": {"text": text}})
        return ZaloDeliveryValidator.receipt(data, user_id)

    def get_oa_info(self) -> dict[str, Any]:
        return self._call(None)

    def health(self) -> bool:
        if not valid_id(self._credentials.oa_id):
            return False
        try:
            identity = self.get_oa_info().get("oa_id")
            return type(identity) in (str, int) and str(identity) == self._credentials.oa_id
        except ZaloSendError:
            return False
