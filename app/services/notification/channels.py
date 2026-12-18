"""Local delivery and the common synchronous channel interface."""

from hashlib import sha256
from typing import Literal, Protocol

from app.core.logger import get_logger

from .config import ChannelName
from .models import ChannelResult, NotificationMessage

logger = get_logger(__name__)


class NotificationChannel(Protocol):
    @property
    def name(self) -> ChannelName: ...
    def send(self, message: NotificationMessage, recipient: str) -> ChannelResult: ...


class LogNotificationChannel:
    name: Literal["log"] = "log"

    def send(self, message: NotificationMessage, recipient: str) -> ChannelResult:
        logger.info(
            "notification=%s kind=%s status=accepted characters=%d",
            sha256(message.notification_id.encode()).hexdigest()[:16],
            message.kind,
            len(message.markdown),
        )
        return ChannelResult(status="accepted")


class DigestChannelAdapter:
    """The legacy boolean contract is safe only for local logging."""

    name = "log"

    def send(self, markdown: str) -> bool:
        logger.info("Legacy digest status=accepted characters=%d", len(markdown))
        return True


class UnconfiguredChannel:
    def __init__(self, name: ChannelName) -> None:
        self.name = name

    def send(self, message: NotificationMessage, recipient: str) -> ChannelResult:
        return ChannelResult(status="not_configured", error_code="channel_unavailable")


def dispatch(
    channel: NotificationChannel, message: NotificationMessage, recipient: str
) -> ChannelResult:
    """Never infer acceptance from an empty acknowledgement or an adapter exception."""
    try:
        result = channel.send(message, recipient)
        if channel.name != "log" and result.status == "accepted" and not result.provider_message_id:
            return ChannelResult(status="unknown", error_code="missing_receipt")
        return result
    except Exception:
        return ChannelResult(status="unknown", error_code="channel_interrupted")
