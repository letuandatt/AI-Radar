"""Bootstrap logic for the Knowledge Repository.

This module bridges the application settings and the RepositoryInitializer,
keeping database-specific configuration details out of the application core.
"""

from typing import TYPE_CHECKING

from app.config.settings import Settings, get_settings
from app.core.logger import get_logger
from app.services.analysis.content_analyzer import ContentAnalyzer
from app.services.analysis.cross_source_analyzer import CrossSourceAnalyzer
from app.services.analysis.pattern_discoverer import PatternDiscoverer
from app.services.analysis.service import AnalysisService
from app.services.repository.config import RepositoryConfig
from app.services.repository.initializer import RepositoryInitializer
from app.services.trend.identifier import TrendIdentifier

if TYPE_CHECKING:
    from collections.abc import Callable

    from httpx import BaseTransport, MockTransport

    from app.core.run_metrics import RunMetrics
    from app.integrations.llm.provider import LLMProvider
    from app.integrations.zalo.policy import ZaloPolicy
    from app.services.email.config import EmailConfig
    from app.services.external_api.service import ExternalAPIService
    from app.services.notification.channels import NotificationChannel
    from app.services.notification.config import ChannelName
    from app.services.notification.service import NotificationService
    from app.services.qa import ChatService, QAService
    from app.services.retrieval.retrieval_service import RetrievalService

logger = get_logger(__name__)


def build_repository_config(settings: Settings) -> RepositoryConfig:
    """Build the RepositoryConfig fully from application settings (E2/E3).

    Storage paths and embedding provider are settings-driven so deployment
    never depends on paths inside the source tree.

    Args:
        settings: Application settings.

    Returns:
        RepositoryConfig for RepositoryInitializer.
    """
    return RepositoryConfig(
        sqlite_path=settings.sqlite_path,
        backup_path=settings.backup_path,
        qdrant_url=settings.qdrant_url,
        qdrant_api_key=settings.qdrant_api_key,
        qdrant_ca_cert=settings.qdrant_ca_cert,
        qdrant_collection="knowledge_objects",
        bm25_index_path=settings.bm25_index_path,
        embedding_provider_type=settings.embedding_provider,
        ollama_base_url=settings.ollama_base_url,
        cohere_api_key=settings.cohere_api_key or None,
    )


def initialize_knowledge_repository(settings: Settings) -> RepositoryInitializer:
    """Build and initialize the Knowledge Repository from application settings.

    Args:
        settings: Application settings.

    Returns:
        Initialized RepositoryInitializer instance.
    """
    config = build_repository_config(settings)

    initializer = RepositoryInitializer(config)

    # Fail fast if critical components are unavailable
    state = initializer.initialize()

    logger.info(
        "Knowledge Repository initialized: sqlite=%d, vector=%d, bm25=%d, healthy=%s",
        state.sqlite_count,
        state.qdrant_count,
        state.bm25_count,
        state.is_healthy,
    )

    return initializer


def create_application_services(initializer: "RepositoryInitializer"):
    """Create ApplicationService and all its dependencies from an initializer.

    This factory function keeps database-specific property access
    (e.g., initializer.qdrant_store) out of the application core module.

    Args:
        initializer: Initialized RepositoryInitializer.

    Returns:
        Fully wired ApplicationService instance.
    """
    from app.services.app_service import ApplicationService
    from app.services.repository.access_service import RepositoryAccessService
    from app.services.repository.lifecycle_service import RepositoryLifecycleService

    access_service = RepositoryAccessService(
        sqlite_store=initializer.sqlite_store,
    )

    lifecycle_service = RepositoryLifecycleService(
        config=initializer.config,
        sqlite_store=initializer.sqlite_store,
        qdrant_store=initializer.qdrant_store,
        bm25_index=initializer.bm25_index,
    )
    lifecycle_service.start()

    return ApplicationService(
        initializer=initializer,
        access_service=access_service,
        lifecycle_service=lifecycle_service,
    )


def create_retrieval_service(initializer: "RepositoryInitializer"):
    """Create RetrievalService and all its dependencies from an initializer.

    This factory function keeps database-specific wiring
    (QdrantVectorStore, BM25Index, EmbeddingProvider) out of
    the application core module.

    Args:
        initializer: Initialized RepositoryInitializer.

    Returns:
        Fully wired RetrievalService instance.
    """
    from app.services.retrieval.fusion_retriever import FusionRetriever
    from app.services.retrieval.metadata_filter import MetadataFilterEngine
    from app.services.retrieval.retrieval_service import RetrievalService
    from app.services.retrieval.vector_search import VectorSearchService

    filter_engine = MetadataFilterEngine()

    vector_search = VectorSearchService(
        qdrant_store=initializer.qdrant_store,
        embedding_provider=initializer.embedding_provider,
        filter_engine=filter_engine,
    )

    fusion_retriever = FusionRetriever(
        vector_search=vector_search,
        bm25_index=initializer.bm25_index,
    )

    return RetrievalService(
        vector_search=vector_search,
        fusion_retriever=fusion_retriever,
        bm25_index=initializer.bm25_index,
        sqlite_store=initializer.sqlite_store,
        filter_engine=filter_engine,
    )


def create_llm_chain(settings: Settings, *, initializer: RepositoryInitializer | None = None):
    """Create the application-wide LLM provider chain from settings.

    ONE chain is shared by analysis and extraction so both workloads share
    one budget, one rate limiter and one fallback policy (provider order,
    model names, budget and alert threshold all come from Settings).

    Args:
        settings: Application settings.

    Returns:
        LLMProviderChain configured from settings.
    """
    from app.integrations.llm.factory import LLMProviderFactory

    # A detached chain must never silently create a second knowledge database.
    storage = {"db_path": initializer.config.sqlite_path} if initializer is not None else {}
    return LLMProviderFactory.create(
        primary_provider=settings.llm_primary_provider,
        fallback_providers=settings.llm_fallback_providers or None,
        ollama_model=settings.ollama_model,
        ollama_base_url=settings.ollama_base_url,
        groq_model=settings.groq_model,
        groq_api_key=settings.groq_api_key,
        daily_budget_usd=settings.llm_daily_budget_usd,
        alert_percent=settings.llm_alert_percent,
        rate_limit_rpm=settings.llm_rate_limit_rpm,
        rate_limit_wait_timeout=settings.llm_rate_limit_wait_timeout,
        daily_token_limit=settings.llm_daily_token_limit,
        daily_request_limit=settings.llm_daily_request_limit,
        **storage,
    )


def create_manual_llm_chain(settings: Settings, *, shared_chain=None, initializer=None):
    """Use Groq for manual adds without changing batch settings or falling back.

    In the main runtime, reuse the application's budget and rate limiter.
    A standalone runner owns its own chain with the configured usage limits.
    Creating the chain does not send a model request.
    """
    if not settings.groq_api_key.get_secret_value().strip():
        raise ValueError("Manual add requires GROQ_API_KEY in the backend environment")
    if not settings.groq_model.strip():
        raise ValueError("Manual add requires GROQ_MODEL in the backend environment")

    if shared_chain is not None:
        from app.integrations.llm.factory import LLMProviderFactory

        chain = LLMProviderFactory.create_groq_view(
            shared_chain, settings.groq_model, settings.groq_api_key
        )
    else:
        manual_settings = settings.model_copy(
            update={"llm_primary_provider": "groq", "llm_fallback_providers": []}
        )
        chain = create_llm_chain(manual_settings, initializer=initializer)
    logger.info("Manual add LLM: provider=groq model=%s fallback=disabled", settings.groq_model)
    return chain


def create_analysis_service(
    initializer: RepositoryInitializer, llm_chain, *, max_groups: int = 20
) -> AnalysisService:
    """Create the analysis component with shared repository and provider dependencies.

    Args:
        initializer: Initialized repository with all stores ready.
        llm_chain: Shared LLM provider chain (see create_llm_chain) —
            injected so analysis and extraction count against one budget.
        max_groups: Maximum number of cross-source groups returned per call.

    Returns:
        AnalysisService preserving analyze()/analyze_batch() for existing callers.
    """
    from app.prompts.loader import PromptLoader
    from app.services.repository.access_service import RepositoryAccessService

    settings = get_settings()

    access_service = RepositoryAccessService(initializer.sqlite_store)

    prompt_loader = PromptLoader()

    content = ContentAnalyzer(
        access_service=access_service,
        llm_provider=llm_chain,
        prompt_loader=prompt_loader,
        max_concurrent=settings.llm_max_concurrent,
    )
    cross_source = CrossSourceAnalyzer(access_service, llm_chain, max_groups=max_groups)
    patterns = PatternDiscoverer(access_service, llm_chain, prompt_loader)
    return AnalysisService(content=content, cross_source=cross_source, patterns=patterns)


def create_trend_service(initializer: RepositoryInitializer, settings: Settings) -> TrendIdentifier:
    """Wire deterministic trend identification without LLM or index dependencies."""
    from app.services.repository.access_service import RepositoryAccessService

    return TrendIdentifier(
        RepositoryAccessService(initializer.sqlite_store), min_count=settings.trend_min_count
    )


def create_importance_service(initializer: RepositoryInitializer, llm_chain, settings: Settings):
    """Wire scoring to the existing repository and shared budget/provider chain."""
    from app.services.importance.scorer import ImportanceScorer
    from app.services.repository.access_service import RepositoryAccessService

    return ImportanceScorer(
        RepositoryAccessService(initializer.sqlite_store), llm_chain, settings.importance
    )


def create_intelligence_service(initializer: RepositoryInitializer, llm_chain):
    """Wire insight generation to the existing repository and shared LLM chain.

    Construction performs no provider call or report generation. Composition is
    exposed separately through IntelligenceComposer and its local runner.
    """
    from app.services.intelligence.insight_generator import InsightGenerator
    from app.services.repository.access_service import RepositoryAccessService

    return InsightGenerator(RepositoryAccessService(initializer.sqlite_store), llm_chain)


def create_digest_service(initializer: RepositoryInitializer, settings: Settings):
    """Wire deterministic digest generation without provider calls or startup work."""
    from app.services.digest.config import DigestConfig
    from app.services.digest.generator import DailyDigestGenerator
    from app.services.repository.access_service import RepositoryAccessService

    return DailyDigestGenerator(
        RepositoryAccessService(initializer.sqlite_store),
        DigestConfig(importance=settings.importance),
    )


def create_qa_service(
    initializer: RepositoryInitializer,
    retrieval_service: "RetrievalService",
    llm_chain: "LLMProvider",
    settings: Settings,
) -> "QAService":
    """Share retrieval, provider limits and one answer semaphore across all web requests."""
    from app.prompts.loader import PromptLoader
    from app.services.qa import (
        AnswerFormatter,
        AnswerGenerator,
        AnswerValidator,
        ContextAssembler,
        ContextSelector,
        ContextValidator,
        QAPromptFactory,
        QAService,
        QueryAnalyzer,
        RAGExecutor,
        RankingService,
        SemanticSearcher,
    )
    from app.services.repository.access_service import RepositoryAccessService
    from app.services.repository.browse_service import BrowseService
    from app.storage.knowledge.browse_store import SQLiteBrowseStore

    config = settings.qa
    access = RepositoryAccessService(initializer.sqlite_store)
    browse = BrowseService(access, SQLiteBrowseStore(initializer.config.sqlite_path))
    loader = PromptLoader()
    executor = RAGExecutor(
        QueryAnalyzer(llm_chain, loader, config),
        SemanticSearcher(retrieval_service, browse, access, config, RankingService(config)),
        ContextSelector(config),
        ContextAssembler(access, config),
        ContextValidator(config),
        QAPromptFactory(loader, config),
        AnswerGenerator(llm_chain, config),
        AnswerValidator(config),
        config,
    )
    return QAService(executor, AnswerFormatter(config))


def create_chat_service(
    initializer: RepositoryInitializer, qa_service: "QAService", settings: Settings
) -> "ChatService":
    """Check pinned records against the same live store used by QA."""
    from app.services.qa import ChatService
    from app.services.repository.access_service import RepositoryAccessService

    return ChatService(qa_service, RepositoryAccessService(initializer.sqlite_store), settings.qa)


def create_notification_channels(
    settings: Settings,
    *,
    zalo_policy: "ZaloPolicy|None" = None,
    zalo_transport: "MockTransport|None" = None,
    email_factory: "Callable[[EmailConfig], NotificationChannel] | None" = None,
) -> "dict[ChannelName, NotificationChannel]":
    """Load only enabled adapters. No network probes or credentials in diagnostics."""
    from app.services.notification.channels import LogNotificationChannel, UnconfiguredChannel

    channels: dict[ChannelName, NotificationChannel] = {}
    for name in settings.notification.enabled_channels:
        if name == "log":
            channels[name] = LogNotificationChannel()
        elif name == "zalo":
            from app.integrations.zalo.credentials import ZaloCredentials, valid_id
            from app.integrations.zalo.policy import ZaloPolicy
            from app.integrations.zalo.zalo_client import ZaloOAClient
            from app.services.notification.channels import ZaloNotificationChannel

            credentials = ZaloCredentials.from_settings(settings)
            if credentials.ready and valid_id(credentials.recipient_id):
                channels[name] = ZaloNotificationChannel(
                    credentials,
                    ZaloOAClient(credentials, transport=zalo_transport),
                    zalo_policy or ZaloPolicy(),
                )
            else:
                logger.warning("Proactive OA delivery is not configured")
                channels[name] = UnconfiguredChannel(name)
        elif name == "email" and email_factory is not None:
            from urllib.parse import urlsplit

            from pydantic_settings import SettingsError

            from app.api.config import WebConfig
            from app.services.email.config import EmailConfig

            try:
                config = EmailConfig()
                config.check_delivery()
                web = WebConfig()
                host = urlsplit(config.public_base_url).hostname
                if (
                    not web.enabled
                    or not web.email_callbacks_enabled
                    or host not in web.allowed_hosts
                ):
                    raise ValueError("Email callbacks unavailable")
                channels[name] = email_factory(config)
            except (ValueError, SettingsError, OSError):
                channels[name] = UnconfiguredChannel(name)
        else:
            channels[name] = UnconfiguredChannel(name)
    return channels


def create_notification_service(
    settings: Settings,
    *,
    transport: "BaseTransport|None" = None,
    zalo_policy: "ZaloPolicy|None" = None,
    zalo_transport: "MockTransport|None" = None,
) -> "NotificationService":
    """Share one persistent repository across delivery channels and callbacks."""
    from app.integrations.email.brevo_client import BrevoEmailClient
    from app.services.email.subscriber_service import SubscriberService
    from app.services.notification.channels import EmailNotificationChannel
    from app.services.notification.service import NotificationService
    from app.storage.knowledge.email_store import EmailStore
    from app.storage.knowledge.notification_store import NotificationStatusStore

    policy = settings.notification
    store = NotificationStatusStore(settings.sqlite_path, policy)
    paused = store.paused_channels()
    if paused:
        active = [name for name in policy.enabled_channels if name not in paused]
        policy = policy.model_copy(update={"enabled_channels": active})
        settings = settings.model_copy(update={"notification": policy})
    subscribers = None

    def email(config: "EmailConfig") -> "NotificationChannel":
        nonlocal subscribers
        from pydantic_settings.exceptions import SettingsError

        from app.api.config import WebConfig
        from app.services.notification.models import NotificationMessage

        subscribers = SubscriberService(EmailStore(store.path, policy), config.soft_bounce_limit)

        def review(db, message):
            if not isinstance(message, NotificationMessage):
                return False
            try:
                web = WebConfig()
                publication = web.publication(
                    settings.digest_enabled
                    and config.public_base_url.rstrip("/") == web.public_origin
                )
                return publication.reviewed_message(db, message)
            except (ValueError, SettingsError, OSError):
                return False

        subscribers.store.review = review
        client = BrevoEmailClient(
            config.brevo_api_key.get_secret_value(),
            sender_email=config.sender_email,
            sender_name=config.sender_name or "AI-Radar",
            transport=transport,
        )
        return EmailNotificationChannel(subscribers, client, config.public_base_url)

    channels = create_notification_channels(
        settings, email_factory=email, zalo_policy=zalo_policy, zalo_transport=zalo_transport
    )
    return NotificationService(channels, policy, store, subscribers)


def publish_digest(settings: Settings, day: str, run: "RunMetrics") -> int:
    """The send job reads local SQLite only. No vector or LLM client is initialized."""
    from app.services.digest.config import DigestConfig
    from app.services.digest.generator import DailyDigestGenerator
    from app.services.notification.digest import publish
    from app.services.repository.access_service import RepositoryAccessService
    from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore

    if not settings.sqlite_path.is_file():
        run.set(digest_status="not_ready")
        return 1
    archive = SQLiteKnowledgeStore(settings.sqlite_path)
    try:
        generator = DailyDigestGenerator(
            RepositoryAccessService(archive), DigestConfig(importance=settings.importance)
        )
        return publish(generator, lambda: create_notification_service(settings), day, run)
    finally:
        archive.close()


def create_external_api_service(
    settings: Settings, *, metrics: "RunMetrics|None" = None, transport: "MockTransport|None" = None
) -> "ExternalAPIService|None":
    """Opt in per internal job. Never register this service on web or MCP."""
    if not settings.external_api.enabled:
        return None
    from app.integrations.external.client import ExternalAPIClient
    from app.services.external_api.service import ExternalAPIService

    return ExternalAPIService(
        ExternalAPIClient(settings.external_api, transport=transport), metrics=metrics
    )
