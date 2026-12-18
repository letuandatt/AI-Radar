"""Small, explicit allowlist until business endpoints have per-request grants."""

import hmac
import secrets
import sqlite3

from fastapi import Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from app.services.identity.limits import keyed
from app.services.identity.sessions import MAX_AGE, Sessions

PREFIX = "/api/v1/auth/"
ROUTES = {("GET", PREFIX + "session")} | {
    ("POST", PREFIX + name)
    for name in ("login", "register", "verify-email", "logout", "logout-all")
}
GUEST_TTL = 600


class AccountBoundary:
    """Generate browser-bound CSRF proofs without exposing credential cookies."""

    def __init__(self, sessions: Sessions, origin: str):
        self.sessions = sessions
        self.origin = origin
        self.secure = origin.startswith("https://")
        self.cookie = "__Host-ai_radar" if self.secure else "ai_radar_local"
        self.guest = self.cookie + "_guest"

    def clear(self, response: Response, cookie: str) -> None:
        response.delete_cookie(cookie, secure=self.secure, httponly=True, samesite="lax")

    def set(self, response: Response, name: str, value: str, age: int = MAX_AGE) -> None:
        response.set_cookie(
            name, value, max_age=age, secure=self.secure, httponly=True, samesite="lax"
        )

    def _valid_nonce(self, nonce: str) -> bool:
        stamp, _, random = nonce.partition(".")
        return (
            stamp.isascii()
            and stamp.isdigit()
            and len(stamp) <= 12
            and len(random) == 43
            and 0 <= self.sessions.clock() - int(stamp) < GUEST_TTL
        )

    def token(self, value: str, *, guest: bool) -> str:
        return keyed(self.sessions.key, "csrf-guest" if guest else "csrf-session", value).hex()

    def issue_guest(self, request: Request, response: Response) -> str:
        nonce = request.cookies.get(self.guest, "")
        if not self._valid_nonce(nonce):
            nonce = f"{int(self.sessions.clock())}.{secrets.token_urlsafe(32)}"
            self.set(response, self.guest, nonce, GUEST_TTL)
        if self.cookie in request.cookies:
            self.clear(response, self.cookie)
        return self.token(nonce, guest=True)

    async def validate(self, request: Request) -> JSONResponse | None:
        """Check the exact browser origin, verb, route and live session before routing."""

        def denied(code: int) -> JSONResponse:
            return JSONResponse(
                {"detail": "Account request denied"}, code, headers={"Cache-Control": "no-store"}
            )

        path = request.scope["path"]
        origin = request.headers.get("origin")
        if (request.method, path) not in ROUTES or request.url.query:
            return denied(403)
        if (origin and origin != self.origin) or str(request.base_url).rstrip("/") != self.origin:
            return denied(403)
        raw = request.cookies.get(self.cookie, "")
        try:
            viewer = await run_in_threadpool(self.sessions.current, raw)
        except sqlite3.Error:
            return denied(503)
        request.state.viewer = viewer
        if request.method == "GET":
            return None
        if request.headers.getlist("origin") != [self.origin]:
            return denied(403)
        if (
            request.headers.get("content-type", "").partition(";")[0].lower().strip()
            != "application/json"
        ):
            return denied(415)
        if path == PREFIX + "logout-all" and viewer is None:
            return denied(401)
        if viewer is None:
            raw = request.cookies.get(self.guest, "")
            if not self._valid_nonce(raw):
                return denied(403)
        expected = self.token(raw, guest=viewer is None)
        supplied = request.headers.getlist("x-csrf-token")
        if len(supplied) != 1 or not hmac.compare_digest(expected.encode(), supplied[0].encode()):
            return denied(403)
        return None
