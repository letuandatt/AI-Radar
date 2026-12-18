"""Atomic subscriber and delivery records, using primitive values only."""

import secrets
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, overload

from app.services.email.models import normalize_email
from app.services.notification.config import NotificationConfig
from app.services.notification.models import ChannelResult, Claim, DeliveryOutcome, FinalStatus
from app.storage.knowledge.delivery_transactions import complete, reconcile_email, reserve
from app.storage.knowledge.email_schema import EMAIL_DDL
from app.storage.knowledge.notification_schema import NOTIFICATION_DDL
from app.storage.knowledge.schema import CREATE_DAILY_DIGESTS_TABLE


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class EmailStore:
    """Short-lived connections allow CLI and async webhook threads to share SQLite."""

    def __init__(self, db_path: str | Path, policy: NotificationConfig | None = None) -> None:
        self.review: Callable[[sqlite3.Connection, object], bool] | None = None
        self.policy = policy or NotificationConfig()
        self.path = Path(db_path).resolve()
        if not self.path.is_file():
            raise FileNotFoundError("Open an existing repository database")
        with self.connection() as conn:
            conn.executescript(EMAIL_DDL + CREATE_DAILY_DIGESTS_TABLE + NOTIFICATION_DDL)
        with self.connection() as conn:
            reconcile_email(conn)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Serialize writes across processes; commit or roll back and always close."""
        conn = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                yield conn
        finally:
            conn.close()

    def subscribe(self, email: str) -> dict[str, Any]:
        """Insert once without reactivating an existing opt-out or bounced address."""
        with self.connection() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO subscribers(email,created_at,unsubscribe_token) "
                "VALUES(?,?,?)",
                (email, now(), secrets.token_urlsafe(32)),
            )
            return dict(
                conn.execute("SELECT * FROM subscribers WHERE email=?", (email,)).fetchone()
            )

    def get(self, email: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM subscribers WHERE email=?", (email,)).fetchone()
            return dict(row) if row else None

    def active(self) -> list[dict[str, Any]]:
        with self.connection() as conn:
            return [
                dict(row)
                for row in conn.execute("SELECT * FROM subscribers WHERE active=1 ORDER BY email")
            ]

    def deactivate(self, email: str, reason: str) -> bool:
        with self.connection() as conn:
            return bool(
                conn.execute(
                    "UPDATE subscribers SET active=0, inactive_reason=? WHERE email=?",
                    (reason, email),
                ).rowcount
            )

    def unsubscribe(self, token: str) -> bool:
        with self.connection() as conn:
            return bool(
                conn.execute(
                    "UPDATE subscribers SET active=0,inactive_reason='unsubscribed' "
                    "WHERE unsubscribe_token=?",
                    (token,),
                ).rowcount
            )

    def event(self, email: str, message_id: str, event: str, limit: int) -> bool:
        """Count a bounce once per message; event receipt and suppression are atomic."""
        with self.connection() as conn:
            if (
                event in {"hard_bounce", "spam", "invalid", "blocked"}
                and conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='account_suppression'"
                ).fetchone()
            ):
                conn.execute(
                    "INSERT OR IGNORE INTO account_suppression VALUES(?,?)", (email, event)
                )
            if not conn.execute("SELECT 1 FROM subscribers WHERE email=?", (email,)).fetchone():
                return False
            inserted = conn.execute(
                "INSERT OR IGNORE INTO email_events VALUES(?,?,?,?)",
                (email, message_id, event, now()),
            ).rowcount
            if not inserted:
                return False
            if event == "soft_bounce":
                conn.execute(
                    "UPDATE subscribers SET soft_bounces=soft_bounces+1 WHERE email=?", (email,)
                )
                conn.execute(
                    "UPDATE subscribers SET active=0,inactive_reason='soft_bounce_limit' "
                    "WHERE email=? AND active=1 AND soft_bounces>=?",
                    (email, limit),
                )
            else:
                conn.execute(
                    "UPDATE subscribers SET active=0,inactive_reason=? WHERE email=?",
                    (event, email),
                )
            return True

    @overload
    def claim(
        self, digest_id: str, email: str, *, digest_date: str, message: object = None
    ) -> Claim | DeliveryOutcome: ...
    @overload
    def claim(self, digest_id: str, email: str, *, digest_date: None = None) -> str | None: ...

    def claim(
        self, digest_id: str, email: str, *, digest_date: str | None = None, message: object = None
    ) -> Claim | DeliveryOutcome | str | None:
        """The original two-argument API still returns an attempt key or None."""
        email = normalize_email(email)
        with self.connection() as conn:
            decision = self._claim(conn, digest_id, email, digest_date, message)
            if digest_date is None:
                return decision.attempt_key if isinstance(decision, Claim) else None
            return decision

    def _claim(
        self,
        conn: sqlite3.Connection,
        digest_id: str,
        email: str,
        day: str | None,
        message: object = None,
    ) -> Claim | DeliveryOutcome:
        identity = "digest:" + digest_id

        def skip(code: str) -> DeliveryOutcome:
            return DeliveryOutcome(
                notification_id=identity,
                kind="digest",
                channel="email",
                recipient=email,
                status="skipped",
                error_code=code,
            )

        if not conn.execute(
            "SELECT 1 FROM subscribers WHERE email=? AND active=1", (email,)
        ).fetchone():
            return skip("inactive")
        if (
            conn.execute("SELECT 1 FROM sqlite_master WHERE name='account_suppression'").fetchone()
            and conn.execute("SELECT 1 FROM account_suppression WHERE email=?", (email,)).fetchone()
        ):
            return skip("inactive")
        if conn.execute("SELECT 1 FROM notification_pauses WHERE channel='email'").fetchone():
            return skip("paused")
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='accounts'").fetchone():
            user = conn.execute(
                "SELECT id,status FROM accounts WHERE email_key=? "
                "AND email_verified_at IS NOT NULL",
                (email,),
            ).fetchone()
            if user:
                if (
                    user["status"] != "active"
                    or not conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE name='account_delivery_preferences'"
                    ).fetchone()
                ):
                    return skip("account_inactive")
                if not conn.execute(
                    "SELECT 1 FROM account_delivery_preferences "
                    "WHERE account_id=? AND email=? AND enabled=1",
                    (user["id"], email),
                ).fetchone():
                    return skip("no_consent")
                if not self.review or not self.review(conn, message):
                    return skip("not_public")
        if day is None:
            saved = conn.execute(
                "SELECT digest_date FROM daily_digests WHERE digest_id=?", (digest_id,)
            ).fetchone()
            if not saved:
                return skip("digest_mismatch")
            day = saved[0]
        original = conn.execute(
            "SELECT * FROM email_deliveries WHERE digest_id=? AND email=?", (digest_id, email)
        ).fetchone()
        mirror = conn.execute(
            "SELECT * FROM notification_deliveries WHERE notification_id=? "
            "AND channel='email' AND recipient=?",
            (identity, email),
        ).fetchone()
        if original:
            if (
                not mirror
                or any(original[k] != mirror[k] for k in ("attempt_key", "status"))
                or original["message_id"] != mirror["provider_message_id"]
            ):
                reconcile_email(conn)
            if original["status"] != "failed" and not mirror:
                mirror = conn.execute(
                    "SELECT * FROM notification_deliveries WHERE notification_id=? "
                    "AND channel='email' AND recipient=?",
                    (identity, email),
                ).fetchone()
                if not mirror:
                    return skip("history_unresolved")
        elif mirror:
            return skip("history_unresolved")
        claim = reserve(conn, self.policy, identity, "email", email, "digest", day)
        if isinstance(claim, Claim):
            conn.execute(
                """
                INSERT INTO email_deliveries VALUES(?,?,?,'sending',NULL,?)
                ON CONFLICT(digest_id,email) DO UPDATE SET attempt_key=excluded.attempt_key,
                status='sending',message_id=NULL,updated_at=excluded.updated_at""",
                (digest_id, email, claim.attempt_key, now()),
            )
        return claim

    def finish(
        self,
        key: str,
        status: FinalStatus,
        message_id: str | None,
        *,
        error_code: str | None = None,
        retryable: bool = False,
        retry_after_seconds: float | None = None,
    ) -> bool:
        if status not in {"accepted", "unknown", "failed"}:
            raise ValueError("Invalid email completion")
        if status == "accepted" and (not message_id or not message_id.strip()):
            status, message_id, error_code = "unknown", None, "missing_receipt"
        result = ChannelResult(
            status=status,
            provider_message_id=message_id,
            error_code=error_code,
            retryable=retryable,
            retry_after_seconds=retry_after_seconds,
        )
        with self.connection() as conn:
            row = conn.execute(
                """
                SELECT n.delivery_id FROM email_deliveries e JOIN notification_deliveries n
                ON n.attempt_key=e.attempt_key AND n.notification_id='digest:'||e.digest_id
                AND n.channel='email' AND n.recipient=e.email
                WHERE e.attempt_key=? AND e.status='sending'""",
                (key,),
            ).fetchone()
            if not row or not complete(conn, self.policy, row[0], key, result, email=True):
                return False
            conn.execute(
                "UPDATE email_deliveries SET status=?,message_id=?,updated_at=? "
                "WHERE attempt_key=? AND status='sending'",
                (status, message_id, now(), key),
            )
            return True

    def delivery(self, digest_id: str, email: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM email_deliveries WHERE digest_id=? AND email=?", (digest_id, email)
            ).fetchone()
            return dict(row) if row else None
