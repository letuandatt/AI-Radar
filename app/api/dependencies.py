"""Authorize the matched template, including nested FastAPI routers."""

import sqlite3
from collections.abc import Callable

from fastapi import HTTPException, Request

from app.services.identity.policy import POLICY, Principal
from app.services.identity.sessions import Sessions

CALLBACKS = {
    ("POST", "/api/webhook/brevo"),
    ("POST", "/api/webhook/zalo"),
    ("GET", "/api/email/unsubscribe"),
    ("POST", "/api/email/unsubscribe"),
}
AUTH = {("GET", "/api/v1/auth/session")} | {
    ("POST", "/api/v1/auth/" + name)
    for name in ("login", "register", "verify-email", "logout", "logout-all")
}


def principal(request: Request) -> Principal | None:
    """None denotes the legacy runtime, never an anonymous accounts request."""
    return request.state.principal if request.app.state.accounts else None


async def authorize(request: Request) -> None:
    if not request.app.state.accounts:
        return
    template = request.scope["route"].path
    if (request.method, template) in CALLBACKS | AUTH:
        return
    actor = principal(request)
    grant = POLICY.get((request.method, template.removeprefix("/api/v1")))
    if not actor or not grant or grant not in actor.permissions:
        raise HTTPException(
            403 if not grant or not actor or actor.account_id else 401, "Access denied"
        )


def write_guard(request: Request, permission: str) -> Callable[[sqlite3.Connection], None] | None:
    """Recheck session and current role inside the same SQLite write transaction."""
    actor = principal(request)
    if actor is None:
        return None
    boundary = request.app.state.accounts
    raw = request.cookies.get(boundary.cookie, "")
    sessions: Sessions = boundary.sessions

    def check(db: sqlite3.Connection) -> None:
        row = sessions.read(db, raw, int(sessions.clock()))
        if not row:
            raise HTTPException(401, "Session required")
        if (
            row["id"] != actor.account_id
            or row["role"] != actor.role
            or permission not in actor.permissions
        ):
            raise HTTPException(403, "Access denied")

    return check
