"""Parse Retry-After without waiting or issuing another request."""

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime


def retry_delay(value: str) -> float | None:
    if value.isascii() and value.isdigit():
        return min(float(value), 1e15)
    try:
        return max(0.0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None
