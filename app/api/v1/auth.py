"""Authentication contracts. Account routes are opened by the HTTP boundary."""

import sqlite3
import unicodedata
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.api.account_boundary import AccountBoundary
from app.services.email.models import normalize_email
from app.services.identity.limits import Limited
from app.services.identity.policy import Principal
from app.services.identity.registration import Registration

router = APIRouter(prefix="/api/v1/auth")


class Empty(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Address(Empty):
    email: Annotated[str, AfterValidator(normalize_email)]


class Password(Empty):
    password: SecretStr = Field(min_length=15, max_length=128)


class Verify(Password):
    token: SecretStr = Field(max_length=128)
    display_name: str

    @field_validator("display_name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if not 1 <= len(value.strip()) <= 60 or any(
            unicodedata.category(c).startswith("C") for c in value
        ):
            raise ValueError("Invalid display name")
        return value.strip()


def registration(request: Request) -> Registration:
    service: Registration | None = request.app.state.registration
    if not service or service.sender is None:
        raise HTTPException(403, "Registration unavailable")
    return service


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def too_many(error: Limited) -> HTTPException:
    return HTTPException(429, "Try again later", headers={"Retry-After": str(error.seconds)})


@router.post("/register", operation_id="registerAccount", status_code=202)
def register(request: Request, body: Address, tasks: BackgroundTasks) -> dict[str, str]:
    service = registration(request)
    try:
        service.accept(client_ip(request))
    except Limited as exc:
        raise too_many(exc) from None
    enqueue(request, tasks, service, body.email)
    return {"detail": "If eligible, check your inbox for a verification link."}


@router.post("/verify-email", operation_id="verifyEmail", status_code=201)
def verify_email(request: Request, body: Verify) -> dict[str, str]:
    if not registration(request).verify(
        body.token.get_secret_value(), body.display_name, body.password.get_secret_value()
    ):
        raise HTTPException(400, "Invalid or expired link")
    return {"detail": "Account created"}


class Login(Address, Password):
    """Credentials never appear in the response."""


class Viewer(BaseModel):
    id: str
    display_name: str
    role: Literal["user", "admin"]
    permissions: list[str]


class SessionView(BaseModel):
    viewer: Viewer | None
    csrf_token: str
    registration_enabled: bool
    recovery_enabled: bool = False


def present(request: Request, response: Response, row: sqlite3.Row | None, raw: str) -> SessionView:
    boundary: AccountBoundary = request.app.state.accounts
    return SessionView(
        viewer=Viewer(
            id=row["id"],
            display_name=row["display_name"],
            role=row["role"],
            permissions=sorted(Principal(row["id"], row["role"], row["auth_version"]).permissions),
        )
        if row
        else None,
        csrf_token=boundary.token(raw, guest=False)
        if row
        else boundary.issue_guest(request, response),
        registration_enabled=request.app.state.registration.sender is not None,
        recovery_enabled=request.app.state.recovery is not None,
    )


@router.get(
    "/session",
    operation_id="getWebSession",
    response_model=SessionView,
    responses={204: {"description": "Legacy web mode"}},
)
def session(request: Request, response: Response) -> SessionView | Response:
    boundary: AccountBoundary | None = request.app.state.accounts
    if not boundary:
        return Response(status_code=204)
    return present(
        request, response, request.state.viewer, request.cookies.get(boundary.cookie, "")
    )


@router.post("/login", operation_id="loginAccount")
def login(request: Request, body: Login, response: Response) -> SessionView:
    boundary: AccountBoundary = request.app.state.accounts
    try:
        raw = boundary.sessions.login(
            body.email,
            body.password.get_secret_value(),
            client_ip(request),
            request.cookies.get(boundary.cookie, ""),
        )
    except Limited as exc:
        raise too_many(exc) from None
    if not raw:
        raise HTTPException(401, "Invalid credentials")
    row = boundary.sessions.current(raw)
    if not row:
        raise HTTPException(401, "Session unavailable")
    boundary.set(response, boundary.cookie, raw)
    boundary.clear(response, boundary.guest)
    return present(request, response, row, raw)


def revoke(request: Request, all_devices: bool) -> Response:
    boundary: AccountBoundary = request.app.state.accounts
    found = boundary.sessions.logout(
        request.cookies.get(boundary.cookie, ""), all_devices=all_devices
    )
    if not found and all_devices:
        raise HTTPException(401, "Session required")
    response = Response(status_code=204)
    boundary.clear(response, boundary.cookie)
    return response


@router.post("/logout", operation_id="logoutAccount", status_code=204)
def logout(request: Request, body: Empty) -> Response:
    return revoke(request, False)


@router.post("/logout-all", operation_id="logoutAllSessions", status_code=204)
def logout_all(request: Request, body: Empty) -> Response:
    return revoke(request, True)


def enqueue(request: Request, tasks: BackgroundTasks, service: Registration, email: str) -> None:
    worker = getattr(request.app.state, "mail_worker", None)
    if worker:
        tasks.add_task(worker.enqueue, service.dispatch, email)
    else:
        tasks.add_task(service.dispatch, email)


class Reset(Empty):
    token: SecretStr = Field(max_length=128)
    new_password: SecretStr = Field(min_length=15, max_length=128)


@router.post("/forgot-password", operation_id="forgotPassword", status_code=202)
def forgot(request: Request, body: Address, tasks: BackgroundTasks) -> dict[str, str]:
    service = request.app.state.recovery
    if not service:
        raise HTTPException(403, "Recovery unavailable")
    try:
        service.accept(client_ip(request))
    except Limited as exc:
        raise too_many(exc) from None
    enqueue(request, tasks, service, body.email)
    return {"detail": "If eligible, check your inbox for a reset link."}


@router.post("/reset-password", operation_id="resetPassword", status_code=204)
def reset_password(request: Request, body: Reset) -> Response:
    service = request.app.state.recovery
    if not service:
        raise HTTPException(403, "Recovery unavailable")
    if not service.reset(body.token.get_secret_value(), body.new_password.get_secret_value()):
        raise HTTPException(400, "Invalid or expired link")
    return Response(status_code=204)


class Confirmation(Empty):
    current_password: SecretStr = Field(min_length=15, max_length=128)


@router.post("/reauthenticate", operation_id="reauthenticate")
def confirm(request: Request, response: Response, body: Confirmation) -> SessionView:
    boundary: AccountBoundary = request.app.state.accounts
    if not boundary:
        raise HTTPException(404, "Accounts unavailable")
    sessions = boundary.sessions
    with sessions.store.connection() as db:
        address = db.execute(
            "SELECT email_key FROM accounts WHERE id=?", (request.state.viewer["id"],)
        ).fetchone()
    if not address:
        raise HTTPException(401, "Session required")
    try:
        raw = sessions.login(
            address[0],
            body.current_password.get_secret_value(),
            client_ip(request),
            request.cookies.get(boundary.cookie, ""),
            reauth=True,
        )
    except Limited as exc:
        raise too_many(exc) from None
    if not raw:
        raise HTTPException(400, "Authentication failed")
    row = sessions.current(raw)
    if not row:
        raise HTTPException(401, "Session required")
    boundary.set(response, boundary.cookie, raw)
    return present(request, response, row, raw)
