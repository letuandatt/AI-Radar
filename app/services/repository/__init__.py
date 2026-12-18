"""Repository management services package."""

from typing import TYPE_CHECKING, Any

from app.services.repository.access_service import RepositoryAccessService

if TYPE_CHECKING:
    from app.services.repository.bootstrap import (
        create_application_services,
        create_retrieval_service,
        initialize_knowledge_repository,
    )
from app.services.repository.config import RepositoryConfig
from app.services.repository.health_monitor import (
    HealthCheckResult,
    HealthReport,
    RepositoryHealthMonitor,
)
from app.services.repository.initializer import (
    ComponentStatus,
    RepositoryInitializer,
    RepositoryState,
    ValidationError,
)
from app.services.repository.lifecycle_service import (
    BackupError,
    BackupResult,
    RepositoryLifecycleService,
    RestoreError,
    RestoreResult,
)
from app.services.repository.query_models import (
    InvalidQueryError,
    KnowledgeDetailResponse,
    KnowledgeItemSummary,
    KnowledgeListResponse,
    KnowledgeQuery,
    PageInfo,
    RepositoryNotFoundError,
    RepositoryStatistics,
    RepositoryUnavailableError,
    SourceHealth,
)

__all__ = [
    # Bootstrap
    "initialize_knowledge_repository",
    "create_application_services",
    "create_retrieval_service",
    # Config
    "RepositoryConfig",
    # Initializer
    "RepositoryInitializer",
    "RepositoryState",
    "ComponentStatus",
    "ValidationError",
    # Access Service
    "RepositoryAccessService",
    # Query Models
    "KnowledgeQuery",
    "KnowledgeListResponse",
    "KnowledgeDetailResponse",
    "KnowledgeItemSummary",
    "PageInfo",
    "RepositoryStatistics",
    "SourceHealth",
    # Error Contract
    "RepositoryNotFoundError",
    "RepositoryUnavailableError",
    "InvalidQueryError",
    # Lifecycle Service
    "RepositoryLifecycleService",
    "BackupResult",
    "RestoreResult",
    "BackupError",
    "RestoreError",
    # Health Monitor
    "RepositoryHealthMonitor",
    "HealthCheckResult",
    "HealthReport",
]


def __getattr__(name: str) -> Any:
    """Import factories only after their service dependencies are defined."""
    if name in {
        "create_application_services",
        "create_retrieval_service",
        "initialize_knowledge_repository",
    }:
        from app.services.repository import bootstrap

        return getattr(bootstrap, name)
    raise AttributeError(name)
