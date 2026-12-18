"""Authenticated self-service. Every identifier comes from the live session."""

import secrets
import sqlite3
import time
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr, StrictBool, field_validator

from app.api.dependencies import principal, write_guard
from app.api.v1.auth import Empty, Verify, too_many
from app.services.identity.credentials import hash_password, verify_password
from app.services.identity.limits import Limited, keyed, reserve

router = APIRouter(prefix="/api/v1/me")


class Profile(BaseModel):
    id: str
    display_name: str
    email: str
    email_verified: bool
    role: Literal["user", "admin"]


class Rename(Empty):
    display_name: str

    @field_validator("display_name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return Verify.validate_name(value)


class PasswordChange(Empty):
    current_password: SecretStr = Field(min_length=15, max_length=128)
    new_password: SecretStr = Field(min_length=15, max_length=128)


class Preference(Empty):
    email_digest: StrictBool


class DeliveryState(BaseModel):
    email_digest: bool
    effective_status: str
    can_change: bool


def current(request: Request, db: sqlite3.Connection) -> sqlite3.Row:
    actor = principal(request)
    guard = write_guard(request, "profile.self")
    if not actor or not guard:
        raise HTTPException(404, "Accounts unavailable")
    guard(db)
    row: sqlite3.Row | None = db.execute(
        "SELECT * FROM accounts WHERE id=? AND email_verified_at IS NOT NULL", (actor.account_id,)
    ).fetchone()
    if not row:
        raise HTTPException(403, "Verification required")
    return row


def store_for(request: Request):
    if not request.app.state.accounts:
        raise HTTPException(404, "Accounts unavailable")
    return request.app.state.identity


def profile(row: sqlite3.Row) -> Profile:
    return Profile(
        id=row["id"],
        display_name=row["display_name"],
        email=row["email_key"],
        email_verified=True,
        role=row["role"],
    )


@router.get("/profile", operation_id="getMyProfile")
def read(request: Request) -> Profile:
    with store_for(request).connection() as db:
        return profile(current(request, db))


@router.put("/profile", operation_id="updateMyProfile")
def rename(request: Request, body: Rename) -> Profile:
    store = store_for(request)
    with store.connection(write=True) as db:
        row = current(request, db)
        if row["display_name"] != body.display_name:
            now = int(time.time())
            db.execute(
                "UPDATE accounts SET display_name=?,updated_at=? WHERE id=?",
                (body.display_name, now, row["id"]),
            )
            store.audit(db, now, "profile_updated", row["id"])
        return profile(current(request, db))


@router.put("/password", operation_id="changeMyPassword", status_code=204)
def password(request: Request, body: PasswordChange) -> Response:
    store = store_for(request)
    boundary = request.app.state.accounts
    try:
        with store.connection(write=True) as db:
            row = current(request, db)
            reserve(
                db,
                keyed(boundary.sessions.key, "change-password", row["id"]),
                int(time.time()),
                900,
                5,
            )
    except Limited as exc:
        raise too_many(exc) from None
    if not verify_password(row["password_hash"], body.current_password.get_secret_value())[0]:
        raise HTTPException(400, "Check your current password")
    encoded = hash_password(body.new_password.get_secret_value())
    with store.connection(write=True) as db:
        current(request, db)
        store.change_password(db, row["id"], encoded, int(time.time()), "password_changed")
    response = Response(status_code=204)
    boundary.clear(response, boundary.cookie)
    return response


def preferences(request: Request, change: Preference | None) -> DeliveryState:
    store = store_for(request)
    with store.connection(write=change is not None) as db:
        row = current(request, db)
        uid, email = row["id"], row["email_key"]
        subscriber = db.execute("SELECT * FROM subscribers WHERE email=?", (email,)).fetchone()
        pref = db.execute(
            "SELECT * FROM account_delivery_preferences WHERE account_id=? AND email=?",
            (uid, email),
        ).fetchone()
        enabled = bool(pref and pref["enabled"])
        blocked = db.execute(
            "SELECT reason FROM account_suppression WHERE email=?", (email,)
        ).fetchone()
        suppressed = bool(blocked or subscriber and not subscriber["active"])
        if change is not None:
            if suppressed and change.email_digest:
                raise HTTPException(409, "Address suppressed")
            if not pref or change.email_digest != enabled:
                now = int(time.time())
                db.execute(
                    "INSERT OR IGNORE INTO subscribers(email,created_at,unsubscribe_token) "
                    "VALUES(?,?,?)",
                    (email, datetime.now(timezone.utc).isoformat(), secrets.token_urlsafe(32)),
                )
                enabled = change.email_digest
                db.execute(
                    """INSERT INTO account_delivery_preferences VALUES(?,?,?,?,'web')
                  ON CONFLICT(account_id) DO UPDATE SET enabled=excluded.enabled,
                  changed_at=excluded.changed_at,source='web'""",
                    (uid, email, enabled, now),
                )
                store.audit(db, now, "digest_opt_in" if enabled else "digest_pause", uid)
        paused = (
            db.execute("SELECT 1 FROM sqlite_master WHERE name='notification_pauses'").fetchone()
            and db.execute("SELECT 1 FROM notification_pauses WHERE channel='email'").fetchone()
        )
        if suppressed:
            status = blocked[0] if blocked else subscriber["inactive_reason"] or "blocked"
        elif change is None and not pref and subscriber:
            status = "confirmation_required"
        elif not enabled:
            status = "paused" if pref or change is not None else "off"
        elif paused:
            status = "paused_by_admin"
        elif not request.app.state.publication.ready:
            status = "setup_incomplete"
        else:
            status = "active"
        return DeliveryState(
            email_digest=enabled, effective_status=status, can_change=not suppressed
        )


@router.get("/notifications", operation_id="getMyNotifications")
def notifications(request: Request) -> DeliveryState:
    return preferences(request, None)


@router.put("/notifications", operation_id="setMyNotifications")
def set_notifications(request: Request, body: Preference) -> DeliveryState:
    return preferences(request, body)
