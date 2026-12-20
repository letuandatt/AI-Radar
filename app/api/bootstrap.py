"""Bridge initialized repository components to the HTTP adapter."""

import logging
import sqlite3
from collections.abc import Callable
from pathlib import Path

from app.api.config import WebConfig
from app.api.factory import WebServices, create_app
from app.api.server import WebServer
from app.api.v1.admin import IntegrationConfig
from app.config.settings import Settings
from app.integrations.zalo.credentials import ZaloCredentials
from app.integrations.zalo.handler import ZaloWebhookHandler
from app.integrations.zalo.zalo_client import ZaloOAClient
from app.services.feedback.service import FeedbackService
from app.services.llm_gateway import LLMGateway, LLMStatus
from app.services.ops.health import build_health
from app.services.qa import ChatService, QAService
from app.services.repository.access_service import RepositoryAccessService
from app.services.repository.browse_service import BrowseService
from app.storage.knowledge.browse_store import SQLiteBrowseStore
from app.storage.knowledge.identity_store import IdentityStore
from app.storage.knowledge.notification_store import NotificationStatusStore
from app.storage.knowledge.zalo_store import ZaloEventStore


def start_web(
    initializer,
    app_service,
    retrieval,
    config: WebConfig,
    *,
    settings: Settings | None = None,
    llm_chain=None,
    llm: LLMGateway | None = None,
    llm_status: Callable[[], LLMStatus] | None = None,
    importance_config=None,
    qa: QAService | None = None,
    chat: ChatService | None = None,
) -> WebServer:
    """Reuse existing services; optional callbacks keep their existing route paths."""
    identity = IdentityStore(initializer.config.sqlite_path)
    if config.auth_mode == "accounts" or identity.path.exists():
        identity.check_mode(config.auth_mode == "accounts")
    subscribers, secret = None, ""
    if config.email_callbacks_enabled:
        from app.services.email.config import EmailConfig
        from app.services.email.subscriber_service import SubscriberService
        from app.storage.knowledge.email_store import EmailStore

        email = EmailConfig()
        secret = email.webhook_secret.get_secret_value()
        subscribers = SubscriberService(
            EmailStore(initializer.config.sqlite_path), email.soft_bounce_limit
        )
    access = RepositoryAccessService(initializer.sqlite_store)
    manual_add = None
    if llm_chain is not None:
        from app.prompts.loader import PromptLoader
        from app.services.analysis.content_analyzer import ContentAnalyzer
        from app.services.extraction.content_sanitizer import ContentSanitizer
        from app.services.extraction.metadata_extractor import MetadataExtractor
        from app.services.importance.scorer import ImportanceScorer
        from app.services.knowledge.manual_add_service import ManualAddService
        from app.services.knowledge.url_fetcher import PublicPageFetcher

        manual_add = ManualAddService(
            app_service,
            access,
            PublicPageFetcher(),
            MetadataExtractor(llm_chain, ContentSanitizer(), max_concurrent=1),
            ContentAnalyzer(access, llm_chain, PromptLoader(), max_concurrent=1),
            ImportanceScorer(access, llm_chain, importance_config),
        )
    history = None
    zalo = None
    if initializer.sqlite_store is not None and Path(initializer.config.sqlite_path).is_file():
        try:
            history = NotificationStatusStore(
                initializer.config.sqlite_path, settings.notification if settings else None
            )
            if settings and settings.zalo_webhook_enabled and chat is not None:
                credentials = ZaloCredentials.from_settings(settings)
                if credentials.webhook_ready:
                    zalo = ZaloWebhookHandler(
                        settings,
                        chat,
                        ZaloEventStore(history.path),
                        history,
                        ZaloOAClient(credentials),
                    )
        except (OSError, sqlite3.Error):
            logging.getLogger(__name__).warning("Notification storage unavailable")

    integrations = IntegrationConfig.from_settings(settings, config) if settings else None
    bound = WebServices(
        app_service,
        BrowseService(
            access,
            SQLiteBrowseStore(initializer.config.sqlite_path),
        ),
        retrieval,
        manual_add,
        FeedbackService(access),
        qa=qa,
        chat=chat,
        llm=llm,
        llm_status=llm_status,
        llm_usage=access.get_llm_usage if initializer.sqlite_store is not None else None,
        notifications=history,
        integrations=integrations,
        llm_activity=access.get_llm_activity if initializer.sqlite_store is not None else None,
        health=build_health(
            initializer, settings, config, retrieval, llm, zalo, subscribers, integrations
        ),
        zalo=zalo,
    )
    return WebServer(
        create_app(
            bound,
            metrics_enabled=settings.metrics_enabled if settings else None,
            identity=identity,
            config=config,
            subscribers=subscribers,
            webhook_secret=secret,
        ),
        config,
    ).start()
