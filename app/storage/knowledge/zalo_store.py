"""Serialize event admission and rate checks in the same local database as delivery."""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import time
from typing import Literal

from filelock import FileLock

from .zalo_schema import ZALO_DDL


class ZaloEventStore:
    def __init__(self, path: Path, *, clock: Callable[[], float] = time):
        self.path = path.resolve()
        self.clock = clock
        self.owner = FileLock(str(self.path) + ".zalo.lock", timeout=0, thread_local=False)
        with self.connection() as conn:
            for statement in ZALO_DDL:
                conn.execute(statement)

    def now(self) -> datetime:
        return datetime.fromtimestamp(self.clock(), timezone.utc)

    @contextmanager
    def connection(self, *, write: bool = True) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=0.15)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                if write:
                    conn.execute("BEGIN IMMEDIATE")
                yield conn
        finally:
            conn.close()

    def recover(self) -> None:
        """Only the worker owning the process lock may reconcile interrupted jobs."""
        if not self.owner.is_locked:
            raise RuntimeError("Missing worker lease")
        with self.connection() as conn:
            conn.execute(
                """UPDATE zalo_events SET status='interrupted',processed_at=?,
                error_code='interrupted',delivery_id=COALESCE(delivery_id,
                    (SELECT delivery_id FROM notification_deliveries n
                    WHERE n.channel='zalo' AND n.notification_id='zalo:'||zalo_events.event_id
                    AND n.recipient=zalo_events.sender_ref))
                WHERE status IN ('received','processing')""",
                (self.now().isoformat(),),
            )

    def purge(self) -> int:
        """Retain unsettled events. Permanent notification keys also guard old replays."""
        with self.connection() as conn:
            return conn.execute(
                """DELETE FROM zalo_events WHERE status='completed'
                AND processed_at<? AND delivery_id IN
                (SELECT delivery_id FROM notification_deliveries
                 WHERE channel='zalo' AND status='accepted')""",
                ((self.now() - timedelta(days=30)).isoformat(),),
            ).rowcount

    @staticmethod
    def _seen(conn: sqlite3.Connection, event_id: str) -> bool:
        return (
            conn.execute(
                """SELECT 1 FROM zalo_events WHERE event_id=?
            UNION ALL SELECT 1 FROM notification_deliveries
            WHERE notification_id=? AND channel='zalo' LIMIT 1""",
                (event_id, "zalo:" + event_id),
            ).fetchone()
            is not None
        )

    def seen(self, event_id: str) -> bool:
        with self.connection(write=False) as conn:
            return self._seen(conn, event_id)

    def accept(
        self, event_id: str, sender_ref: str, user_limit: int, global_limit: int
    ) -> Literal["received", "duplicate", "limited"]:
        with self.connection() as conn:
            if self._seen(conn, event_id):
                return "duplicate"
            now = self.now()
            total, per_user = conn.execute(
                """SELECT COUNT(*),COALESCE(SUM(sender_ref=?),0)
                FROM zalo_events WHERE received_at>?""",
                (sender_ref, (now - timedelta(minutes=1)).isoformat()),
            ).fetchone()
            if total >= global_limit or per_user >= user_limit:
                return "limited"
            conn.execute(
                """INSERT INTO zalo_events(event_id,event_name,sender_ref,
                received_at,status) VALUES(?,'user_send_text',?,?,'received')""",
                (event_id, sender_ref, now.isoformat()),
            )
            return "received"

    def cancel(self, event_id: str) -> None:
        with self.connection() as conn:
            conn.execute(
                "DELETE FROM zalo_events WHERE event_id=? AND status='received'", (event_id,)
            )

    def begin(self, event_id: str) -> bool:
        with self.connection() as conn:
            return bool(
                conn.execute(
                    """UPDATE zalo_events SET status='processing'
                WHERE event_id=? AND status='received'""",
                    (event_id,),
                ).rowcount
            )

    def finish(
        self,
        event_id: str,
        qa_status: str | None,
        delivery_id: str | None,
        error: str | None = None,
    ) -> None:
        with self.connection() as conn:
            conn.execute(
                """UPDATE zalo_events SET status=?,processed_at=?,qa_status=?,
                delivery_id=?,error_code=? WHERE event_id=?
                AND status IN ('received','processing')""",
                (
                    "interrupted" if error else "completed",
                    self.now().isoformat(),
                    qa_status,
                    delivery_id,
                    error,
                    event_id,
                ),
            )
