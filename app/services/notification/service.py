"""Synchronous orchestration with no network retries or sleeps."""

import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import suppress
from typing import Protocol

from app.core.logger import get_logger
from app.core.metrics import active as metrics
from app.services.email.models import normalize_email
from app.services.email.subscriber_service import SubscriberService

from .channels import (
    EmailNotificationChannel,
    NotificationChannel,
    UnconfiguredChannel,
    ZaloNotificationChannel,
    dispatch,
    outcome,
)
from .config import ChannelName, NotificationConfig
from .models import ChannelResult, Claim, DeliveryOutcome, NotificationKind, NotificationMessage

logger = get_logger(__name__)


class DeliveryStore(Protocol):
    def claim(
        self,
        notification_id: str,
        channel: ChannelName,
        recipient: str,
        kind: NotificationKind,
        *,
        digest_date: str | None = None,
    ) -> Claim | DeliveryOutcome: ...
    def finish(self, delivery_id: str, attempt_key: str, result: ChannelResult) -> bool: ...


class NotificationService:
    def __init__(
        self,
        channels: Mapping[ChannelName, NotificationChannel],
        policy: NotificationConfig,
        store: DeliveryStore,
        subscribers: SubscriberService | None = None,
    ):
        self.channels = channels
        self.policy = policy
        self.store = store
        self.subscribers = subscribers

    def send(
        self, message: NotificationMessage, *, recipients: Mapping[str, Sequence[str]] | None = None
    ) -> list[DeliveryOutcome]:
        results = []
        for name in self.policy.enabled_channels:
            allowed = recipients.get(name, ()) if recipients is not None else None
            if allowed is not None and not allowed:
                continue
            adapter = self.channels.get(name)
            if name == "email" and message.kind != "digest":
                results.append(
                    outcome(
                        message,
                        name,
                        "",
                        ChannelResult(status="skipped", error_code="unsupported_kind"),
                    )
                )
                continue
            if not adapter or adapter.name != name or isinstance(adapter, UnconfiguredChannel):
                results.append(
                    outcome(
                        message,
                        name,
                        "",
                        ChannelResult(status="not_configured", error_code="channel_unavailable"),
                    )
                )
                continue
            if name == "zalo":
                if not isinstance(adapter, ZaloNotificationChannel):
                    results.append(
                        outcome(
                            message,
                            name,
                            "",
                            ChannelResult(
                                status="not_configured", error_code="channel_unavailable"
                            ),
                        )
                    )
                    continue
                uid = adapter.credentials.recipient_id
                if allowed is not None and uid not in allowed:
                    continue
                denied = adapter.check(message, uid)
                if denied:
                    results.append(outcome(message, name, "", denied))
                    continue
                results.append(
                    self._deliver(message, adapter, adapter.credentials.reference("uid", uid))
                )
                continue
            if name == "email":
                if (
                    not isinstance(adapter, EmailNotificationChannel)
                    or not self.subscribers
                    or self.subscribers is not adapter.subscribers
                ):
                    results.append(
                        outcome(
                            message,
                            name,
                            "",
                            ChannelResult(
                                status="not_configured", error_code="subscriber_store_missing"
                            ),
                        )
                    )
                    continue
                try:
                    active = dict.fromkeys(
                        normalize_email(str(s.email)) for s in self.subscribers.list_active()
                    )
                except (sqlite3.Error, ValueError):
                    results.append(
                        outcome(
                            message,
                            name,
                            "",
                            ChannelResult(status="failed", error_code="storage_busy"),
                        )
                    )
                    continue
                selected = set()
                for address in allowed or ():
                    try:
                        selected.add(normalize_email(address))
                    except ValueError:
                        continue
                for email in active:
                    if allowed is None or email in selected:
                        results.append(adapter.deliver(message, email))
            elif allowed is None or "log" in allowed:
                results.append(self._deliver(message, adapter, "log"))
        for item in results:
            metrics.get().increment(
                "notification_deliveries_total", dict(channel=item.channel, status=item.status)
            )
        return results

    def _deliver(
        self, message: NotificationMessage, adapter: NotificationChannel, recipient: str
    ) -> DeliveryOutcome:
        try:
            claim = self.store.claim(
                message.notification_id,
                adapter.name,
                recipient,
                message.kind,
                digest_date=message.digest_date,
            )
        except sqlite3.Error:
            return outcome(
                message,
                adapter.name,
                recipient,
                ChannelResult(status="failed", error_code="storage_busy"),
            )
        if isinstance(claim, DeliveryOutcome):
            return claim
        if isinstance(adapter, ZaloNotificationChannel):
            result = adapter.send(
                message, adapter.credentials.recipient_id, attempt_key=claim.attempt_key
            )
        else:
            result = dispatch(adapter, message, recipient)
        try:
            saved = self.store.finish(claim.delivery_id, claim.attempt_key, result)
        except Exception:
            with suppress(Exception):
                self.store.finish(
                    claim.delivery_id,
                    claim.attempt_key,
                    ChannelResult(status="unknown", error_code="storage_uncertain"),
                )
            saved = False
        if not saved:
            logger.warning("Notification result needs reconciliation")
            result = ChannelResult(status="unknown", error_code="storage_uncertain")
        return outcome(message, adapter.name, recipient, result, claim.delivery_id)
