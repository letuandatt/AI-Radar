"""Services layer for business logic."""

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .app_service import ApplicationSaveResult, ApplicationService
    from .source_config_service import SourceConfigService
    from .source_validator import (
        BaseValidator,
        GitHubValidator,
        HuggingFaceValidator,
        RSSValidator,
    )

__all__ = [
    "ApplicationService",
    "ApplicationSaveResult",
    "BaseValidator",
    "GitHubValidator",
    "HuggingFaceValidator",
    "RSSValidator",
    "SourceConfigService",
]


def __getattr__(name: str) -> Any:
    """Keep importing service contracts independent from repository bootstrap."""
    if name not in __all__:
        raise AttributeError(name)
    if name in {"ApplicationSaveResult", "ApplicationService"}:
        module = "app_service"
    elif name == "SourceConfigService":
        module = "source_config_service"
    else:
        module = "source_validator"
    return getattr(import_module(f".{module}", __name__), name)
