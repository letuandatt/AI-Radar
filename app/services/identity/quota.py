"""One atomic admission per web question, shared by JSON and SSE."""

import sqlite3
from collections.abc import Callable
from datetime import datetime, timezone

from pydantic import BaseModel

from app.models.read_scope import ReadScope, visibility
from app.services.identity.limits import Limited
from app.services.identity.sessions import Sessions
from app.services.qa import QAError, QANotFoundError


class Quota(BaseModel):
    used: int
    limit: int
    reset_at: datetime


def quota(
    sessions: Sessions,
    account: str,
    limit: int,
    guard: Callable[[sqlite3.Connection], None],
    *,
    take: bool,
    scope: ReadScope | None,
    pin: str | None = None,
) -> Quota:
    with sessions.store.connection(write=take) as db:
        guard(db)
        now = int(sessions.clock())
        day = now // 86400
        reset = (day + 1) * 86400
        if take:
            condition, params = visibility(scope)
            if not db.execute(
                "SELECT 1 FROM knowledge_objects WHERE deleted_at IS NULL "
                f"AND (? IS NULL OR id=?) AND {condition} LIMIT 1",
                [pin, pin, *params],
            ).fetchone():
                if pin is not None:
                    raise QANotFoundError("Knowledge item not found")
                raise QAError("No readable collection")
            if (
                not limit
                or not db.execute(
                    """INSERT INTO chat_quota(account_id,utc_day,used) VALUES(?,?,1)
                ON CONFLICT(account_id,utc_day) DO UPDATE SET used=used+1 WHERE used<?""",
                    (account, day, limit),
                ).rowcount
            ):
                raise Limited(reset - now)
        row = db.execute(
            "SELECT used FROM chat_quota WHERE account_id=? AND utc_day=?", (account, day)
        ).fetchone()
        return Quota(
            used=row[0] if row else 0,
            limit=limit,
            reset_at=datetime.fromtimestamp(reset, timezone.utc),
        )
