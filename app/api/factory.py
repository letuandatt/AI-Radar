"""Dependency-injected API factory. Importing/exporting schema opens no database."""

import asyncio
import logging
import os
import sqlite3
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.account_boundary import AccountBoundary
from app.api.config import WebConfig
from app.api.dependencies import authorize
from app.api.middleware import Monitoring
from app.api.security import CallbackPrivacy, LocalLiveness, SecurityBoundary
from app.api.v1.admin import IntegrationConfig
from app.api.v1.admin import router as admin_router
from app.api.v1.admin_accounts import router as accounts_router
from app.api.v1.auth import router as auth_router
from app.api.v1.chat import router as chat_router
from app.api.v1.feedback import router as feedback_router
from app.api.v1.llm import router as llm_router
from app.api.v1.me import router as me_router
from app.api.v1.models import ApiError, LLMStatus
from app.api.v1.notifications import router as notifications_router
from app.api.v1.ops import router as ops_router
from app.api.v1.routes import router
from app.api.v1.zalo import router as zalo_router
from app.core.metrics import PROCESS, MetricsRegistry
from app.integrations.zalo.handler import ZaloWebhookHandler
from app.services.app_service import ApplicationService
from app.services.email.config import EmailConfig
from app.services.email.subscriber_service import SubscriberService
from app.services.feedback.service import FeedbackService
from app.services.identity.account_mail import MailWorker
from app.services.identity.recovery import Recovery
from app.services.identity.registration import Registration
from app.services.identity.sessions import Sessions
from app.services.knowledge.manual_add_service import ManualAddService
from app.services.llm_gateway import LLMGateway
from app.services.ops.health import HealthService
from app.services.qa import ChatService, QAError, QAService
from app.services.repository.browse_service import BrowseService
from app.services.repository.query_models import InvalidQueryError, RepositoryError
from app.services.retrieval.retrieval_models import RetrievalError
from app.services.retrieval.retrieval_service import RetrievalService
from app.storage.knowledge.identity_store import IdentityStore
from app.storage.knowledge.notification_store import NotificationStatusStore
from app.version import VERSION


@dataclass(frozen=True)
class WebServices:
    """Runtime references are private server state, never serialized."""

    app_service: ApplicationService
    browse: BrowseService
    retrieval: RetrievalService | None = None
    manual_add: ManualAddService | None = None
    feedback: FeedbackService | None = None
    qa: QAService | None = None
    chat: ChatService | None = None
    llm: LLMGateway | None = None
    llm_status: Callable[[], LLMStatus] | None = None
    llm_usage: Callable[[int], dict[str, Any]] | None = None
    notifications: NotificationStatusStore | None = None
    zalo: ZaloWebhookHandler | None = None
    integrations: IntegrationConfig | None = None
    health: HealthService | None = None
    llm_activity: Callable[[int], list[dict[str, Any]]] | None = None


def create_app(
    services: WebServices | None = None,
    *,
    config: WebConfig | None = None,
    subscribers: SubscriberService | None = None,
    registration_sender: Callable[[str, str], None] | None = None,
    recovery_sender: Callable[[str, str], None] | None = None,
    identity: IdentityStore | None = None,
    webhook_secret: str = "",
    metrics: MetricsRegistry | None = None,
    metrics_enabled: bool | None = None,
) -> FastAPI:
    """Create a bound app, or an offline schema-only app with unavailable data routes."""
    config = config or WebConfig()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.mail_worker:
            app.state.mail_worker.start()
        handler = getattr(app.state.services, "zalo", None)
        if handler is not None:
            handler.start()
        monitor = app.state.health
        try:
            if monitor:
                monitor.start()
                await asyncio.to_thread(monitor.initial.wait, 3)
            yield
        finally:
            if monitor:
                await asyncio.to_thread(monitor.stop)
            if app.state.mail_worker:
                app.state.mail_worker.close()
            if handler is not None:
                handler.close()

    app = FastAPI(
        lifespan=lifespan,
        dependencies=[Depends(authorize)],
        title="AI-Radar",
        version=VERSION,
        debug=False,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs" if config.docs_enabled else None,
        redoc_url=None,
    )
    accounts = None
    app.state.registration = None
    app.state.mail_worker = None
    app.state.recovery = None
    if config.auth_mode == "accounts":
        if not identity:
            raise RuntimeError("Accounts require an initialized database")
        identity.check_mode(True)
        identity.prepare_quota()
        app.state.publication = config.publication(
            bool(services and services.integrations and services.integrations.email_configured)
        )
        app.state.publication.install(identity)
        if config.trusted_proxy:
            with identity.connection() as db:
                if not db.execute(
                    "SELECT 1 FROM identity_state WHERE activated_at IS NOT NULL"
                ).fetchone():
                    raise RuntimeError("Migrate feedback before enabling a public origin")
        if config.account_mail_enabled:
            worker = MailWorker(config.public_origin, EmailConfig())
            app.state.mail_worker = worker
            registration_sender = worker.sender("register")
            recovery_sender = worker.sender("reset")
        if config.registration_enabled and not registration_sender:
            raise RuntimeError("Registration requires account mail or a test mailbox")
        key = config.csrf_secret.get_secret_value().encode()
        if recovery_sender:
            app.state.recovery = Recovery(identity, key, recovery_sender)
        else:
            with identity.connection(write=True) as db:
                db.execute("DELETE FROM account_challenges WHERE purpose='reset'")
        accounts = AccountBoundary(Sessions(identity, key), config.public_origin)
        app.state.registration = Registration(
            identity, key, registration_sender if config.registration_enabled else None
        )
    elif identity and identity.path.exists():
        identity.check_mode(False)
    app.state.metrics = metrics or PROCESS
    app.state.metrics_enabled = (
        metrics_enabled
        if metrics_enabled is not None
        else os.getenv("METRICS_ENABLED", "true").lower() in ("true", "1", "yes")
    )
    app.include_router(
        ops_router, responses={code: {"model": ApiError} for code in (401, 403, 404, 503)}
    )
    app.state.web_config = config
    app.state.accounts = accounts
    app.include_router(
        auth_router,
        responses={code: {"model": ApiError} for code in (400, 401, 403, 413, 415, 422, 429, 503)},
    )
    app.include_router(me_router)
    app.include_router(accounts_router)
    app.state.identity = identity
    app.state.services = services
    app.state.health = services.health if services else None
    app.state.admin_writes = bool(config.username)
    app.include_router(
        admin_router,
        responses={code: {"model": ApiError} for code in (401, 403, 409, 422, 503)},
    )
    app.include_router(zalo_router, include_in_schema=False)
    app.include_router(
        notifications_router,
        responses={code: {"model": ApiError} for code in (401, 403, 404, 422, 500, 503)},
    )
    app.state.app_service = services.app_service if services else None
    app.include_router(
        router,
        responses={code: {"model": ApiError} for code in (400, 401, 403, 404, 413, 422, 500, 503)},
    )
    app.include_router(
        feedback_router,
        responses={code: {"model": ApiError} for code in (401, 403, 404, 413, 415, 422, 500, 503)},
    )
    app.include_router(
        chat_router,
        responses={
            code: {"model": ApiError} for code in (400, 401, 403, 404, 413, 415, 422, 500, 503)
        },
    )
    app.include_router(
        llm_router,
        responses={code: {"model": ApiError} for code in (401, 403, 422, 500, 503)},
    )
    if subscribers is not None:
        from app.api.routes.email_webhook import create_router

        app.include_router(create_router(subscribers, webhook_secret), include_in_schema=False)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        return JSONResponse({"detail": "Invalid request"}, 422)

    @app.exception_handler(Exception)
    async def safe_error(request: Request, error: Exception):
        # Do not log URLs, authorization, request bodies or exception payloads.
        logging.getLogger(__name__).error("API operation failed")
        code = (
            400
            if isinstance(error, InvalidQueryError)
            else 503
            if isinstance(error, (QAError, RepositoryError, RetrievalError, sqlite3.Error))
            else 500
        )
        return JSONResponse(
            {"detail": "Invalid query" if code == 400 else "Service unavailable"},
            code,
            headers={"Cache-Control": "no-store", "X-Request-ID": request.state.request_id},
        )

    app.add_middleware(SecurityBoundary, config=config, accounts=accounts)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[config.public_origin] if accounts else config.origins,
        allow_credentials=True,
        expose_headers=["X-Request-ID"],
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Content-Type", "X-CSRF-Token" if accounts else "Authorization"],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.allowed_hosts)
    app.add_middleware(CallbackPrivacy)
    app.add_middleware(Monitoring, registry=app.state.metrics)
    app.add_middleware(LocalLiveness)
    return app
