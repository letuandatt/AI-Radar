"""Bounded transactional email submission; no recipient data in error messages."""

import html as html_lib
from collections.abc import Callable
from time import sleep
from uuid import uuid4

import httpx

from app.integrations.retry import retry_delay
from app.services.email.models import http_url, normalize_email


class EmailSendError(RuntimeError):
    """Unknown indicates that the provider may already have accepted the email."""

    def __init__(
        self,
        message: str,
        *,
        unknown: bool = False,
        retryable: bool = False,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.unknown = unknown
        self.retryable = retryable and not unknown
        self.retry_after = retry_after if self.retryable else None


class BrevoEmailClient:
    """Send one recipient per request, with at most three total attempts."""

    def __init__(
        self,
        api_key: str,
        *,
        sender_email: str,
        sender_name: str = "AI-Radar",
        transport: httpx.BaseTransport | None = None,
        pause: Callable[[float], None] = sleep,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Brevo API key is required")
        self._key = api_key
        self._sender = {"email": normalize_email(sender_email), "name": sender_name}
        self._transport = transport
        self._pause = pause

    def send_digest(
        self,
        to_email: str,
        subject: str,
        html: str,
        unsubscribe_link: str,
        *,
        plain: str = "",
        idempotency_key: str | None = None,
        single_attempt: bool = False,
    ) -> str:
        """Return Brevo's message ID on acceptance; preserve one key across retries."""
        http_url(unsubscribe_link, https_only=True)
        if not subject.strip() or "\r" in subject or "\n" in subject or not html.strip():
            raise ValueError("Expected nonblank content and a single-line subject")
        footer = (
            '<p><a href="' + html_lib.escape(unsubscribe_link, quote=True) + '">Unsubscribe</a></p>'
        )
        html_body = (
            html.replace("</body>", footer + "</body>", 1) if "</body>" in html else html + footer
        )
        payload = {
            "sender": self._sender,
            "to": [{"email": normalize_email(to_email)}],
            "subject": subject,
            "htmlContent": html_body,
            "textContent": plain + "\n\nUnsubscribe: " + unsubscribe_link,
            "headers": {"idempotencyKey": idempotency_key or str(uuid4())},
            "tags": ["ai-radar-digest"],
        }
        unknown = False
        with httpx.Client(timeout=20, transport=self._transport, follow_redirects=False) as client:
            for attempt in range(1 if single_attempt else 3):
                wait = float(2**attempt)
                try:
                    response = client.post(
                        "https://api.brevo.com/v3/smtp/email",
                        json=payload,
                        headers={"api-key": self._key, "accept": "application/json"},
                    )
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    if single_attempt:
                        raise EmailSendError("Connection unavailable", retryable=True) from None
                    error = "Brevo connection failed"
                except httpx.TransportError:
                    if single_attempt:
                        raise EmailSendError("Response unavailable", unknown=True) from None
                    unknown = True
                    error = "Brevo response unavailable; acceptance is uncertain"
                else:
                    if response.status_code == 201:
                        try:
                            message_id = response.json()["messageId"]
                            if (
                                not isinstance(message_id, str)
                                or not message_id.strip()
                                or len(message_id) > 512
                                or any(c.isspace() or not c.isprintable() for c in message_id)
                            ):
                                raise ValueError("Missing message ID")
                        except (ValueError, KeyError, TypeError):
                            raise EmailSendError(
                                "Invalid Brevo acceptance response", unknown=True
                            ) from None
                        return message_id
                    if single_attempt:
                        code = response.status_code
                        if code == 429:
                            raise EmailSendError(
                                "Rate limited",
                                retryable=True,
                                retry_after=retry_delay(response.headers.get("Retry-After", "")),
                            )
                        try:
                            duplicate = response.json().get("code") == "duplicate_parameter"
                        except (ValueError, AttributeError):
                            duplicate = False
                        raise EmailSendError(
                            "Brevo submission failed",
                            unknown=duplicate or code == 408 or not 400 <= code < 500,
                        )
                    if response.status_code >= 500:
                        unknown = True
                    if response.status_code not in {429, 500, 502, 503, 504}:
                        try:
                            duplicate = response.json().get("code") == "duplicate_parameter"
                        except (ValueError, AttributeError):
                            duplicate = False
                        raise EmailSendError(
                            f"Brevo rejected request (HTTP {response.status_code})",
                            unknown=unknown or duplicate,
                        )
                    error = f"Brevo temporarily unavailable (HTTP {response.status_code})"
                    retry_after = response.headers.get("Retry-After", "")
                    if retry_after:
                        try:
                            wait = max(wait, float(retry_after))
                        except ValueError:
                            raise EmailSendError(
                                "Brevo requested a deferred retry", unknown=unknown
                            )
                        if not 0 <= wait <= 30:
                            raise EmailSendError(
                                "Brevo requested a deferred retry", unknown=unknown
                            )
                if attempt == 2:
                    raise EmailSendError(error, unknown=unknown)
                self._pause(wait)
        raise AssertionError("Unreachable")

    def send_account(self, email: str, purpose: str, origin: str, token: str) -> None:
        """Send once, plain text only. No HTML tracking or newsletter metadata."""
        import re
        from hashlib import sha256
        from urllib.parse import urlsplit
        from uuid import UUID

        http_url(origin, https_only=True)
        parts = urlsplit(origin)
        if (
            parts.path
            or parts.query
            or parts.fragment
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token)
        ):
            raise ValueError("Invalid account link")
        subject, path, minutes = {
            "register": ("Verify your AI-Radar email", "verify-email", 30),
            "reset": ("Reset your AI-Radar password", "reset-password", 15),
        }[purpose]
        link = f"{origin}/{path}#token={token}"
        key = str(UUID(bytes=sha256((purpose + token).encode()).digest()[:16], version=4))
        payload = {
            "sender": self._sender,
            "to": [{"email": normalize_email(email)}],
            "subject": subject,
            "headers": {"idempotencyKey": key},
            "textContent": f"{subject} within {minutes} minutes.\n\n{link}\n\n"
            "If you did not request this, ignore this email.",
        }
        try:
            with httpx.Client(
                timeout=10, transport=self._transport, follow_redirects=False, trust_env=False
            ) as client:
                response = client.post(
                    "https://api.brevo.com/v3/smtp/email",
                    json=payload,
                    headers={"api-key": self._key, "accept": "application/json"},
                )
        except httpx.TransportError:
            raise EmailSendError("Account mail outcome unknown", unknown=True) from None
        if response.status_code != 201:
            raise EmailSendError("Account mail unavailable", unknown=response.status_code >= 500)
