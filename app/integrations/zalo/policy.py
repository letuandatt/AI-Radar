"""Only a trusted policy source can authorize a particular proactive CS message."""

from collections.abc import Callable
from dataclasses import dataclass
from time import time
from typing import Literal

from app.services.notification.models import NotificationMessage

from .credentials import ZaloCredentials


@dataclass(frozen=True, repr=False)
class ZaloGrant:
    oa_id: str
    uid: str
    notification_id: str
    kind: Literal["digest", "alert"]
    purpose: str
    last_interaction: float
    expires_at: float
    has_permission: bool
    eligible: bool
    blocked: bool
    free: bool


GrantSource = Callable[[str, str, str], ZaloGrant | None]


class ZaloPolicy:
    def __init__(self, source: GrantSource | None = None, *, clock: Callable[[], float] = time):
        self.source = source
        self.clock = clock

    def allows(self, credentials: ZaloCredentials, message: NotificationMessage, uid: str) -> bool:
        if (
            not self.source
            or message.kind not in ("alert", "digest")
            or uid != credentials.recipient_id
        ):
            return False
        try:
            grant = self.source(credentials.oa_id, uid, message.notification_id)
            now = self.clock()
            return (
                isinstance(grant, ZaloGrant)
                and grant.uid == uid
                and grant.oa_id == credentials.oa_id
                and grant.notification_id == message.notification_id
                and grant.kind == message.kind
                and grant.purpose == "cs"
                and grant.has_permission is True
                and grant.eligible is True
                and grant.blocked is False
                and grant.free is True
                and now < grant.expires_at
                and 0 <= now - grant.last_interaction < 48 * 3600
            )
        except Exception:
            return False
