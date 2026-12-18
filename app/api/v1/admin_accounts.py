"""Minimal account directory and append-only security history."""

import re
import sqlite3
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from app.api.dependencies import principal, write_guard
from app.api.v1.auth import Empty
from app.storage.knowledge.identity_store import IdentityStore

router = APIRouter(prefix="/api/v1/admin")
Role = Literal["user", "admin"]
Status = Literal["active", "disabled"]


class RoleChange(Empty):
    role: Role


class StatusChange(Empty):
    status: Status


class DirectoryEntry(BaseModel):
    id: str
    display_name: str
    masked_email: str
    role: Role
    status: Status
    created_at: datetime


class Directory(BaseModel):
    items: list[DirectoryEntry]
    next_cursor: str | None


class Event(BaseModel):
    occurred_at: datetime
    action: str
    actor_id: str | None
    target_id: str | None
    request_id: str
    outcome: str
    old_value: str | None
    new_value: str | None


class History(BaseModel):
    items: list[Event]
    next_cursor: str | None


def store(request: Request) -> IdentityStore:
    if not principal(request):
        raise HTTPException(404, "Accounts unavailable")
    result: IdentityStore = request.app.state.identity
    return result


def entry(row: sqlite3.Row) -> DirectoryEntry:
    local, domain = row["email_key"].rsplit("@", 1)
    return DirectoryEntry(
        id=row["id"],
        display_name=row["display_name"],
        masked_email=local[:1] + "***@" + domain[:1] + "***",
        role=row["role"],
        status=row["status"],
        created_at=datetime.fromtimestamp(row["created_at"], timezone.utc),
    )


def position(cursor: str | None, *, audit: bool = False) -> tuple[int, str | int]:
    if cursor is None:
        return (2**63 - 1, 2**63 - 1 if audit else "")
    stamp, _, key = cursor.partition(".")
    if not re.fullmatch("[0-9]{1,12}", stamp) or not re.fullmatch(
        "[0-9]{1,18}" if audit else "[0-9a-f-]{36}", key
    ):
        raise HTTPException(400, "Invalid cursor")
    return int(stamp), int(key) if audit else key


def cursor_for(rows: list[sqlite3.Row], limit: int, column: str) -> str | None:
    if len(rows) <= limit:
        return None
    return f"{rows[limit - 1][column]}.{rows[limit - 1]['id']}"


@router.get("/accounts", operation_id="listAccounts")
def directory(
    request: Request,
    role: Role | None = None,
    status: Status | None = None,
    cursor: str | None = None,
    limit: int = Query(25, ge=1, le=100),
) -> Directory:
    with store(request).connection() as db:
        rows = db.execute(
            """SELECT id,email_key,display_name,role,status,created_at FROM accounts
         WHERE (created_at,id)<(?,?) AND (? IS NULL OR role=?) AND (? IS NULL OR status=?)
         ORDER BY created_at DESC,id DESC LIMIT ?""",
            (*position(cursor), role, role, status, status, limit + 1),
        ).fetchall()
        return Directory(
            items=[entry(r) for r in rows[:limit]],
            next_cursor=cursor_for(rows, limit, "created_at"),
        )


@router.get("/security-events", operation_id="listSecurityEvents")
def events(
    request: Request,
    day: date | None = None,
    action: str | None = None,
    outcome: Literal["ok", "denied"] | None = None,
    cursor: str | None = None,
    limit: int = Query(25, ge=1, le=100),
) -> History:
    start = (
        int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()) if day else 0
    )
    end = start + 86400 if day else 2**63 - 1
    with store(request).connection() as db:
        rows = db.execute(
            """SELECT e.*,c.old_value,c.new_value FROM security_events e
          LEFT JOIN security_changes c ON e.id=c.event_id WHERE (e.occurred_at,e.id)<(?,?)
          AND occurred_at>=? AND occurred_at<? AND (? IS NULL OR action=?)
          AND (? IS NULL OR outcome=?) ORDER BY occurred_at DESC,e.id DESC LIMIT ?""",
            (
                *position(cursor, audit=True),
                start,
                end,
                action,
                action,
                outcome,
                outcome,
                limit + 1,
            ),
        ).fetchall()
        return History(
            items=[Event.model_validate(dict(r)) for r in rows[:limit]],
            next_cursor=cursor_for(rows, limit, "occurred_at"),
        )


def mutate(
    request: Request, uid: str, field: Literal["role", "status", "revoke"], value: str = ""
) -> DirectoryEntry:
    repo = store(request)
    actor = principal(request)
    guard = write_guard(request, "accounts.manage")
    if not guard or not actor:
        raise HTTPException(403, "Access denied")
    with repo.connection(write=True) as db:
        guard(db)
        now = int(request.app.state.accounts.sessions.clock())
        if now - request.state.viewer["created_at"] >= 300:
            raise HTTPException(403, "Reauthentication required")
        row = db.execute("SELECT * FROM accounts WHERE id=?", (uid,)).fetchone()
        if not row:
            raise HTTPException(404, "Account not found")
        change = None
        if field != "revoke":
            if row[field] == value:
                return entry(row)
            if value in ("user", "disabled") and (
                uid == actor.account_id
                or row["role"] == "admin"
                and row["status"] == "active"
                and not db.execute(
                    "SELECT 1 FROM accounts WHERE id<>? AND role='admin' AND status='active'",
                    (uid,),
                ).fetchone()
            ):
                raise HTTPException(409, "An active administrator is required")
            db.execute(f"UPDATE accounts SET {field}=? WHERE id=?", (value, uid))
            change = (row[field], value)
        repo.invalidate(db, uid, now)
        repo.audit(db, now, "account_" + field, actor.account_id, target=uid, change=change)
        return entry(db.execute("SELECT * FROM accounts WHERE id=?", (uid,)).fetchone())


@router.put("/accounts/{account_id}/role", operation_id="setAccountRole")
def role(request: Request, account_id: str, body: RoleChange) -> DirectoryEntry:
    return mutate(request, account_id, "role", body.role)


@router.put("/accounts/{account_id}/status", operation_id="setAccountStatus")
def status(request: Request, account_id: str, body: StatusChange) -> DirectoryEntry:
    return mutate(request, account_id, "status", body.status)


@router.post("/accounts/{account_id}/revoke-sessions", operation_id="revokeAccountSessions")
def revoke(request: Request, account_id: str, body: Empty) -> DirectoryEntry:
    return mutate(request, account_id, "revoke")
