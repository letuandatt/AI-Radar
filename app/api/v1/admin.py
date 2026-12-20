"""Operator views over aggregate data. No secrets, provider probes or direct sends."""

from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, StrictBool, TypeAdapter
from pydantic_settings import SettingsError

from app.api.config import WebConfig
from app.api.dependencies import principal, write_guard
from app.api.v1.llm import _integer_days
from app.api.v1.routes import services
from app.config.settings import Settings
from app.integrations.zalo.credentials import ZaloCredentials, valid_id
from app.services.email.config import EmailConfig
from app.services.notification.config import ChannelName

router = APIRouter(prefix="/api/v1/admin")


class ActivityBucket(BaseModel):
    start: AwareDatetime
    attempts: int
    tokens: int
    cost_usd: float
    errors: int


class IntegrationConfig(BaseModel):
    """Only non-sensitive settings known by the web process at startup."""

    model_config = ConfigDict(frozen=True)
    daily_budget_usd: float
    daily_token_limit: int | None
    daily_request_limit: int | None
    email_callbacks: bool
    email_configured: bool
    zalo_configured: bool
    external_api: bool
    mcp_enabled: bool

    @classmethod
    def from_settings(cls, settings: Settings, web: WebConfig) -> "IntegrationConfig":
        email_ready = False
        if "email" in settings.notification.enabled_channels and web.email_callbacks_enabled:
            try:
                mail = EmailConfig()
                mail.check_delivery()
                email_ready = (
                    web.enabled
                    and urlsplit(mail.public_base_url).hostname in web.allowed_hosts
                    and (
                        web.auth_mode != "accounts"
                        or (
                            settings.digest_enabled
                            and mail.public_base_url.rstrip("/") == web.public_origin
                        )
                    )
                )
            except (ValueError, SettingsError, OSError):
                pass
        credentials = ZaloCredentials.from_settings(settings)
        try:
            mcp_enabled = TypeAdapter(bool).validate_python(settings.mcp_enabled or False)
        except ValueError:
            mcp_enabled = False
        return cls(
            daily_budget_usd=settings.llm_daily_budget_usd,
            daily_token_limit=settings.llm_daily_token_limit,
            daily_request_limit=settings.llm_daily_request_limit,
            email_callbacks=web.email_callbacks_enabled,
            email_configured=email_ready,
            zalo_configured=credentials.ready and valid_id(credentials.recipient_id),
            external_api=settings.external_api.enabled,
            mcp_enabled=mcp_enabled,
        )


class IntegrationState(IntegrationConfig):
    enabled_channels: list[ChannelName]
    paused_channels: list[ChannelName]
    can_edit: bool
    history_available: bool
    zalo_webhook: bool
    manual_add: bool


class ChannelPause(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paused: StrictBool


@router.get("/activity", operation_id="getAdminActivity")
def activity(
    request: Request, days: Annotated[int, Query(ge=1, le=30), BeforeValidator(_integer_days)] = 7
) -> list[ActivityBucket]:
    """Hourly points for 24 hours, otherwise daily points for a rolling UTC window."""
    read = services(request).llm_activity
    if read is None:
        raise HTTPException(503, "Activity unavailable")
    return [ActivityBucket.model_validate(row) for row in read(days)]


def can_edit(request: Request) -> bool:
    actor = principal(request)
    return (
        "integrations.write" in actor.permissions if actor else bool(request.app.state.admin_writes)
    )


@router.get("/integrations", operation_id="getAdminIntegrations")
def integrations(request: Request) -> IntegrationState:
    bound = services(request)
    cfg = bound.integrations
    if cfg is None:
        raise HTTPException(503, "Configuration unavailable")
    store = bound.notifications
    enabled = store.policy.enabled_channels if store else []
    paused = store.paused_channels() if store else set()
    return IntegrationState(
        **cfg.model_dump(),
        enabled_channels=enabled,
        paused_channels=[name for name in enabled if name in paused],
        can_edit=bool(can_edit(request) and store),
        history_available=store is not None,
        zalo_webhook=bound.zalo is not None,
        manual_add=bound.manual_add is not None,
    )


@router.put("/integrations/{channel}", operation_id="setChannelPause")
def set_channel_pause(
    request: Request, channel: ChannelName, change: ChannelPause
) -> IntegrationState:
    """Limit future notification jobs without modifying credentials or the deployment allowlist."""
    # SecurityBoundary checks Basic credentials and allowed browser origins first.
    if (
        not can_edit(request)
        or not request.headers.get("origin")
        or request.headers.get("content-type", "").split(";")[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(403, "Authenticated web session required")
    bound = services(request)
    if bound.integrations is None or bound.notifications is None:
        raise HTTPException(503, "Configuration unavailable")
    if channel not in bound.notifications.policy.enabled_channels:
        raise HTTPException(409, "Channel disabled by operator")
    guard = write_guard(request, "integrations.write")
    actor = principal(request)

    def authorize_change(db):
        if guard and actor:
            guard(db)
            old = bool(
                db.execute(
                    "SELECT 1 FROM notification_pauses WHERE channel=?", (channel,)
                ).fetchone()
            )
            if old != change.paused:
                request.app.state.identity.audit(
                    db,
                    int(request.app.state.accounts.sessions.clock()),
                    "channel_" + channel,
                    actor.account_id,
                    change=("enabled", "paused") if change.paused else ("paused", "enabled"),
                )

    bound.notifications.set_paused(
        channel, change.paused, guard=authorize_change if guard else None
    )
    return integrations(request)
