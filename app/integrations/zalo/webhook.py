"""Authenticate original OA bytes before trusting any event data."""

import hashlib
import hmac
import json
import re
from typing import Any

from .credentials import ZaloCredentials

MAX_BYTES = 65536


class EventError(ValueError):
    def __init__(self, status: int):
        self.status = status
        super().__init__("Invalid OA event")


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Duplicate key")
        result[name] = value
    return result


def _invalid(value: str) -> None:
    raise ValueError("Invalid JSON number")


def json_object(body: bytes) -> dict[str, Any]:
    try:
        data = json.loads(body.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_invalid)
        if isinstance(data, dict):
            return data
    except (ValueError, RecursionError):
        pass
    raise EventError(400)


def verify_webhook_signature(
    raw_body: bytes, signature: str, *, app_id: str, timestamp: str, oa_secret: str
) -> bool:
    if not (
        oa_secret.strip()
        and app_id.strip()
        and isinstance(timestamp, str)
        and re.fullmatch(r"[0-9]{1,16}", timestamp)
        and isinstance(signature, str)
        and re.fullmatch(r"mac=[a-fA-F0-9]{64}", signature)
    ):
        return False
    digest = hashlib.sha256(
        app_id.encode() + raw_body + timestamp.encode() + oa_secret.encode()
    ).hexdigest()
    return hmac.compare_digest(digest, signature[4:].lower())


def authenticate(
    body: bytes,
    signatures: list[str],
    credentials: ZaloCredentials,
    *,
    now_ms: int,
    window: int = 300,
) -> dict[str, Any]:
    if len(body) > MAX_BYTES:
        raise EventError(413)
    if not credentials.webhook_ready:
        raise EventError(503)
    if len(signatures) != 1:
        raise EventError(401)
    data = json_object(body)
    timestamp = data.get("timestamp")
    if not isinstance(timestamp, str) or not re.fullmatch("[0-9]{1,16}", timestamp):
        raise EventError(400)
    if not verify_webhook_signature(
        body,
        signatures[0],
        app_id=credentials.app_id,
        timestamp=timestamp,
        oa_secret=credentials.oa_secret.get_secret_value(),
    ):
        raise EventError(401)
    recipient = data.get("recipient")
    if (
        not isinstance(data.get("app_id"), str)
        or not isinstance(recipient, dict)
        or not isinstance(recipient.get("id"), str)
    ):
        raise EventError(400)
    if data["app_id"] != credentials.app_id or recipient["id"] != credentials.oa_id:
        raise EventError(403)
    if abs(now_ms - int(timestamp)) > window * 1000:
        raise EventError(401)
    return data
