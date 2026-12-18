"""Read-only history with the same minimal projection on both routes."""

import re
from datetime import date as Date
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, BeforeValidator

from app.api.v1.routes import services
from app.services.notification.config import ChannelName
from app.services.notification.models import DeliveryStatus, NotificationDelivery, NotificationKind
from app.storage.knowledge.notification_store import NotificationStatusStore

router = APIRouter(prefix="/api/v1/notifications")


def day(value: object) -> object:
    if not isinstance(value, str) or Date.fromisoformat(value).isoformat() != value:
        raise ValueError("Expected YYYY-MM-DD")
    return value


def integer(value: object) -> object:
    if isinstance(value, str) and not re.fullmatch("[0-9]+", value):
        raise ValueError("Expected an integer")
    return value


class NotificationDeliveryView(BaseModel):
    delivery_id: str
    notification_id: str
    kind: NotificationKind
    channel: ChannelName
    recipient: str
    status: DeliveryStatus
    error_code: str | None
    attempts: int
    digest_date: str | None
    created_at: datetime
    updated_at: datetime


def project(row: NotificationDelivery) -> NotificationDeliveryView:
    # Only internally generated UUIDs are safe to expose verbatim.
    identity = row.notification_id
    try:
        if str(UUID(identity.removeprefix(row.kind + ":"))) != identity.removeprefix(
            row.kind + ":"
        ):
            identity = "redacted"
    except ValueError:
        identity = "redacted"
    return NotificationDeliveryView(
        delivery_id=row.delivery_id,
        notification_id=identity,
        kind=row.kind,
        channel=row.channel,
        recipient={"log": "log", "email": "***@***", "zalo": "***"}[row.channel],
        status=row.status,
        error_code=row.error_code,
        attempts=row.attempts,
        digest_date=row.digest_date,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def history(request: Request) -> NotificationStatusStore:
    store: NotificationStatusStore | None = services(request).notifications
    if store is None:
        raise HTTPException(503, "Notification history unavailable")
    return store


@router.get("", operation_id="listNotifications")
def notifications(
    request: Request,
    kind: NotificationKind | None = None,
    channel: ChannelName | None = None,
    status: DeliveryStatus | None = None,
    date: Annotated[str, Query(), BeforeValidator(day)] | None = None,
    digest_date: Annotated[str, Query(), BeforeValidator(day)] | None = None,
    limit: Annotated[int, Query(ge=1, le=200), BeforeValidator(integer)] = 50,
) -> list[NotificationDeliveryView]:
    rows = history(request).list(
        kind=kind, channel=channel, status=status, date=date, digest_date=digest_date, limit=limit
    )
    return [project(row) for row in rows]


@router.get("/{delivery_id}", operation_id="getNotification")
def notification(request: Request, delivery_id: str) -> NotificationDeliveryView:
    row = history(request).get(delivery_id)
    if row is None:
        raise HTTPException(404, "Notification not found")
    return project(row)
