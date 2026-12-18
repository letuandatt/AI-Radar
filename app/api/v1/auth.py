"""Authentication contracts. Account routes are opened by the HTTP boundary."""

import unicodedata
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.services.email.models import normalize_email
from app.services.identity.limits import Limited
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
    tasks.add_task(service.dispatch, body.email)
    return {"detail": "If eligible, check your inbox for a verification link."}


@router.post("/verify-email", operation_id="verifyEmail", status_code=201)
def verify_email(request: Request, body: Verify) -> dict[str, str]:
    if not registration(request).verify(
        body.token.get_secret_value(), body.display_name, body.password.get_secret_value()
    ):
        raise HTTPException(400, "Invalid or expired link")
    return {"detail": "Account created"}
