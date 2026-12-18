"""Strict, content-free delivery records and transient message envelopes."""

import re
from datetime import date, datetime, timezone
from typing import Annotated, Literal, Self
from uuid import NAMESPACE_URL, uuid4, uuid5

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from .config import ChannelName

NotificationKind = Literal["digest", "alert", "system"]
DeliveryStatus = Literal["sending", "accepted", "failed", "unknown", "skipped", "not_configured"]
FinalStatus = Literal["accepted", "failed", "unknown", "skipped", "not_configured"]
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9:_-]{0,127}$")]
Timestamp = AwareDatetime


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, frozen=True)


def event_id(kind: Literal["alert", "system"], event_key: str) -> str:
    """Pass the persisted event key, including the occurrence, on every retry."""
    if not event_key.strip():
        raise ValueError("Missing event identity")
    return kind + ":" + str(uuid5(NAMESPACE_URL, f"ai-radar:{kind}:{event_key}"))


class NotificationMessage(Contract):
    notification_id: Identifier = Field(default_factory=lambda: str(uuid4()))
    kind: NotificationKind
    subject: str = Field(min_length=1, max_length=200, repr=False)
    markdown: str = Field(min_length=1, max_length=100_000, repr=False)
    html: str | None = Field(default=None, max_length=500_000, repr=False)
    plain: str | None = Field(default=None, max_length=100_000, repr=False)
    metadata: dict[str, str] = Field(default_factory=dict, max_length=16, repr=False)
    digest_id: Identifier | None = None
    digest_date: str | None = None

    @model_validator(mode="after")
    def validate_content(self) -> Self:
        if any(
            v is not None and not v.strip()
            for v in (self.subject, self.markdown, self.html, self.plain)
        ) or re.search(r"[\r\n]", self.subject):
            raise ValueError("Invalid content or subject")
        if self.metadata.keys() - {"locale", "category", "source", "severity"} or any(
            not re.fullmatch(r"[\w.-]{1,64}", v) for v in self.metadata.values()
        ):
            raise ValueError("Only descriptive metadata is allowed")
        if self.kind == "digest":
            if (
                not self.digest_id
                or self.notification_id != "digest:" + self.digest_id
                or not self.digest_date
                or date.fromisoformat(self.digest_date).isoformat() != self.digest_date
            ):
                raise ValueError("Invalid digest identity")
        elif (
            self.digest_id is not None
            or self.digest_date is not None
            or self.notification_id.startswith("digest:")
        ):
            raise ValueError("Unexpected digest identity")
        return self


class ChannelResult(Contract):
    status: FinalStatus
    provider_message_id: str | None = Field(default=None, max_length=512, repr=False)
    error_code: Identifier | None = None
    retryable: bool = False
    retry_after_seconds: float | None = Field(default=None, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def check_retry(self) -> Self:
        if (self.retryable and self.status != "failed") or (
            self.retry_after_seconds is not None and not self.retryable
        ):
            raise ValueError("Only a retryable failure can be rescheduled")
        if self.provider_message_id is not None and not self.provider_message_id.strip():
            raise ValueError("Invalid receipt")
        return self


class DeliveryOutcome(Contract):
    delivery_id: str | None = None
    notification_id: Identifier
    kind: NotificationKind
    channel: ChannelName
    recipient: str = Field(repr=False)
    status: DeliveryStatus
    provider_message_id: str | None = Field(default=None, repr=False)
    error_code: Identifier | None = None
    reused: bool = False


class Claim(Contract):
    delivery_id: str
    attempt_key: str = Field(repr=False)
    attempts: int = Field(ge=1)


class NotificationDelivery(DeliveryOutcome):
    delivery_id: str
    attempts: int = Field(ge=1)
    created_at: Timestamp
    updated_at: Timestamp
    retryable: bool = False
    next_retry_at: Timestamp | None = None
    digest_date: str | None = None

    @field_validator("created_at", "updated_at", "next_retry_at")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(timezone.utc) if value else None
