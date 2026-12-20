"""Short-lived connections to the same durable SQLite file as the digest archive."""

import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from app.services.notification.config import ChannelName, NotificationConfig
from app.services.notification.models import (
    ChannelResult,
    Claim,
    DeliveryOutcome,
    DeliveryStatus,
    Identifier,
    NotificationDelivery,
    NotificationKind,
)

from .delivery_transactions import complete, reconcile_email, reserve
from .notification_schema import NOTIFICATION_STATEMENTS
from .schema import CREATE_DAILY_DIGESTS_TABLE


class NotificationStatusStore:
    def __init__(self, db_path: str | Path, policy: NotificationConfig | None = None):
        self.path = Path(db_path).resolve()
        if not self.path.is_file():
            raise FileNotFoundError("Expected an existing repository")
        self.policy = policy or NotificationConfig()
        with self.connection(write=True) as conn:
            for sql in [CREATE_DAILY_DIGESTS_TABLE, *NOTIFICATION_STATEMENTS]:
                conn.execute(sql)
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='email_deliveries'").fetchone():
                reconcile_email(conn)

    @contextmanager
    def connection(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                if write:
                    conn.execute("BEGIN IMMEDIATE")
                yield conn
        finally:
            conn.close()

    def paused_channels(self) -> set[ChannelName]:
        with self.connection() as conn:
            return {row[0] for row in conn.execute("SELECT channel FROM notification_pauses")}

    def set_paused(
        self,
        channel: ChannelName,
        paused: bool,
        *,
        guard: Callable[[sqlite3.Connection], None] | None = None,
    ) -> None:
        """A pause can only narrow the channels explicitly selected by the operator."""
        if channel not in self.policy.enabled_channels:
            raise ValueError("Channel disabled")
        with self.connection(write=True) as conn:
            if guard:
                guard(conn)
            if paused:
                conn.execute("INSERT OR IGNORE INTO notification_pauses VALUES (?)", (channel,))
            else:
                conn.execute("DELETE FROM notification_pauses WHERE channel=?", (channel,))

    def claim(
        self,
        notification_id: str,
        channel: ChannelName,
        recipient: str,
        kind: NotificationKind,
        *,
        digest_date: str | None = None,
    ) -> Claim | DeliveryOutcome:
        if channel == "email":
            raise ValueError("Only EmailStore may claim email")
        if channel == "log":
            recipient = "log"
        elif channel != "zalo" or not re.fullmatch(r"[a-f0-9]{64}", recipient):
            raise ValueError("Expected a pseudonymous recipient key")
        TypeAdapter(Identifier).validate_python(notification_id)
        TypeAdapter(NotificationKind).validate_python(kind)
        with self.connection(write=True) as conn:
            return reserve(
                conn, self.policy, notification_id, channel, recipient, kind, digest_date
            )

    def finish(self, delivery_id: str, attempt_key: str, result: ChannelResult) -> bool:
        with self.connection(write=True) as conn:
            if (
                result.status == "accepted"
                and not result.provider_message_id
                and conn.execute(
                    "SELECT 1 FROM notification_deliveries WHERE delivery_id=? AND channel<>'log'",
                    (delivery_id,),
                ).fetchone()
            ):
                result = ChannelResult(status="unknown", error_code="missing_receipt")
            return complete(conn, self.policy, delivery_id, attempt_key, result, email=False)

    def get(self, delivery_id: str, **filters: Any) -> NotificationDelivery | None:
        rows = self.list(delivery_id=delivery_id, limit=1, **filters)
        return rows[0] if rows else None

    def list(
        self,
        *,
        kind: NotificationKind | None = None,
        channel: ChannelName | None = None,
        status: DeliveryStatus | None = None,
        date: str | None = None,
        digest_date: str | None = None,
        limit: int | None = None,
        delivery_id: str | None = None,
    ) -> list[NotificationDelivery]:
        if limit is None:
            limit = self.policy.history_limit
        if not 1 <= limit <= 500:
            raise ValueError("Invalid history limit")
        clauses = []
        values: list[Any] = []
        for column, value in (
            ("kind", kind),
            ("channel", channel),
            ("status", status),
            ("date(created_at)", date),
            ("digest_date", digest_date),
            ("delivery_id", delivery_id),
        ):
            if value is not None:
                clauses.append(column + "=?")
                values.append(value)
        where = " AND ".join(clauses) or "1"
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM notification_deliveries WHERE "
                + where
                + " ORDER BY created_at DESC,delivery_id ASC LIMIT ?",
                (*values, limit),
            )
            return [
                NotificationDelivery.model_validate(
                    {k: row[k] for k in row.keys() if k != "attempt_key"}
                )
                for row in rows
            ]
