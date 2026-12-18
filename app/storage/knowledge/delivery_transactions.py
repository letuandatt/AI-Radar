"""Shared SQL primitives. The caller owns one short BEGIN IMMEDIATE transaction."""

import sqlite3
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.services.notification.config import ChannelName, NotificationConfig
from app.services.notification.models import ChannelResult, Claim, DeliveryOutcome, NotificationKind


def publication_error(conn: sqlite3.Connection, digest_id: str, day: str) -> str | None:
    """Reject rebuilds and unresolved legacy mail even before the first new send."""
    if not conn.execute(
        "SELECT 1 FROM daily_digests WHERE digest_id=? AND digest_date=? AND total_items>0",
        (digest_id, day),
    ).fetchone():
        return "digest_mismatch"
    if conn.execute(
        "SELECT 1 FROM digest_publications WHERE digest_date=? AND digest_id<>?", (day, digest_id)
    ).fetchone():
        return "rebuild_blocked"
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='email_deliveries'"
    ).fetchone():
        orphan = conn.execute("""
            SELECT 1 FROM email_deliveries e
            LEFT JOIN daily_digests d ON e.digest_id=d.digest_id
            LEFT JOIN digest_publications p ON e.digest_id=p.digest_id
            WHERE d.digest_id IS NULL AND p.digest_id IS NULL LIMIT 1
        """).fetchone()
        if orphan:
            return "history_unresolved"
    return None


def reserve(
    conn: sqlite3.Connection,
    policy: NotificationConfig,
    notification_id: str,
    channel: ChannelName,
    recipient: str,
    kind: NotificationKind,
    digest_date: str | None,
) -> Claim | DeliveryOutcome:
    """Email callers must check subscriber state and reconcile the original row first."""
    identity = (notification_id, channel, recipient)

    def declined(code: str) -> DeliveryOutcome:
        return DeliveryOutcome(
            notification_id=notification_id,
            kind=kind,
            channel=channel,
            recipient=recipient,
            status="skipped",
            error_code=code,
        )

    now = datetime.now(timezone.utc)
    stamp = now.isoformat()
    if kind == "digest":
        if not digest_date or not notification_id.startswith("digest:"):
            return declined("digest_mismatch")
        error = publication_error(conn, notification_id[7:], digest_date)
        if error:
            return declined(error)
    elif digest_date or notification_id.startswith("digest:"):
        return declined("digest_mismatch")
    row = conn.execute(
        "SELECT * FROM notification_deliveries WHERE notification_id=? "
        "AND channel=? AND recipient=?",
        identity,
    ).fetchone()
    if row:
        if row["kind"] != kind:
            return declined("identity_conflict")
        due = (
            row["status"] == "failed"
            and row["retryable"]
            and row["next_retry_at"]
            and row["next_retry_at"] <= stamp
        )
        if row["attempts"] >= policy.max_attempts or not (
            due or row["status"] in ("skipped", "not_configured")
        ):
            return DeliveryOutcome(
                notification_id=notification_id,
                kind=kind,
                channel=channel,
                recipient=recipient,
                status=row["status"],
                delivery_id=row["delivery_id"],
                provider_message_id=row["provider_message_id"],
                error_code=row["error_code"],
                reused=True,
            )
    if digest_date:
        conn.execute(
            "INSERT OR IGNORE INTO digest_publications VALUES(?,?,?)",
            (digest_date, notification_id[7:], stamp),
        )
    claim = Claim(
        delivery_id=row["delivery_id"] if row else str(uuid4()),
        attempt_key=str(uuid4()),
        attempts=row["attempts"] + 1 if row else 1,
    )
    conn.execute(
        """
        INSERT INTO notification_deliveries(delivery_id,notification_id,channel,recipient,
            kind,digest_date,
            status,attempt_key,attempts,created_at,updated_at)
        VALUES(?,?,?,?,?,?,'sending',?,?,?,?)
        ON CONFLICT(notification_id,channel,recipient) DO UPDATE SET
            status='sending',attempt_key=excluded.attempt_key,attempts=excluded.attempts,
            retryable=0,next_retry_at=NULL,updated_at=excluded.updated_at,
            provider_message_id=NULL,error_code=NULL
    """,
        (
            claim.delivery_id,
            *identity,
            kind,
            digest_date,
            claim.attempt_key,
            claim.attempts,
            stamp,
            stamp,
        ),
    )
    return claim


def complete(
    conn: sqlite3.Connection,
    policy: NotificationConfig,
    delivery_id: str,
    key: str,
    result: ChannelResult,
    *,
    email: bool,
) -> bool:
    row = conn.execute(
        """SELECT attempts FROM notification_deliveries
        WHERE delivery_id=? AND attempt_key=? AND status='sending' AND (channel='email')=?""",
        (delivery_id, key, email),
    ).fetchone()
    if not row:
        return False
    now = datetime.now(timezone.utc)
    retry = result.retryable and row["attempts"] < policy.max_attempts
    due = None
    if retry:
        delay = min(60, policy.retry_backoff_seconds * 2 ** (row["attempts"] - 1))
        try:
            due = (now + timedelta(seconds=max(delay, result.retry_after_seconds or 0))).isoformat()
        except OverflowError:
            retry = False
    conn.execute(
        """UPDATE notification_deliveries SET status=?,provider_message_id=?,error_code=?,
        updated_at=?,retryable=?,next_retry_at=?
        WHERE delivery_id=? AND attempt_key=? AND status='sending'""",
        (
            result.status,
            result.provider_message_id,
            result.error_code,
            now.isoformat(),
            retry,
            due,
            delivery_id,
            key,
        ),
    )
    return True


def reconcile_email(conn: sqlite3.Connection) -> None:
    """Import identifiable legacy rows, preserving the authority of email_deliveries."""
    conn.execute("""
        INSERT OR IGNORE INTO digest_publications(digest_date,digest_id,selected_at)
        SELECT d.digest_date,e.digest_id,MIN(e.updated_at) FROM email_deliveries e
        JOIN daily_digests d ON d.digest_id=e.digest_id GROUP BY e.digest_id
    """)
    for row in conn.execute("""
        SELECT e.*,p.digest_date FROM email_deliveries e
        JOIN digest_publications p ON p.digest_id=e.digest_id
        LEFT JOIN notification_deliveries n ON n.notification_id='digest:'||e.digest_id
            AND n.channel='email' AND n.recipient=lower(trim(e.email))
        WHERE n.delivery_id IS NULL OR n.attempt_key<>e.attempt_key OR n.status<>e.status
        OR n.provider_message_id IS NOT e.message_id
    """):
        conn.execute(
            """
            INSERT INTO notification_deliveries(delivery_id,notification_id,kind,channel,
                recipient,status,provider_message_id,attempt_key,attempts,digest_date,created_at,updated_at)
            VALUES(?,?,'digest','email',?,?,?,?,1,?,?,?)
            ON CONFLICT(notification_id,channel,recipient) DO UPDATE SET
            status=excluded.status,attempt_key=excluded.attempt_key,
            provider_message_id=excluded.provider_message_id,updated_at=excluded.updated_at,
            error_code=NULL,retryable=0,next_retry_at=NULL
        """,
            (
                str(uuid4()),
                "digest:" + row["digest_id"],
                row["email"].strip().lower(),
                row["status"],
                row["message_id"],
                row["attempt_key"],
                row["digest_date"],
                row["updated_at"],
                row["updated_at"],
            ),
        )
