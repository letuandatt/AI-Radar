"""Read-only dependencies and shared eligibility for MCP operations."""

from dataclasses import dataclass
from typing import Any

from app.services.repository.access_service import RepositoryAccessService
from app.services.repository.browse_models import BrowseQuery
from app.services.repository.browse_service import BrowseService

from .config import MCPConfig
from .readonly import Search


@dataclass(frozen=True)
class KnowledgeTools:
    retrieval: Search
    browse: BrowseService
    access: RepositoryAccessService
    config: MCPConfig

    def _eligible(self) -> frozenset[str]:
        names = self.config.allowed_source_names
        if not names:
            return frozenset()
        return self.browse.matching_ids(BrowseQuery(source_names=list(names)))

    def search_knowledge(
        self, query: str, top_k: int = 10, source_types: list[str] | None = None
    ) -> dict[str, Any]:
        if not self._eligible():
            return {"query": query.strip(), "method": "hybrid", "total_matches": 0, "results": []}
        return {"error": "search_unavailable"}

    def get_knowledge_item(self, item_id: str) -> dict[str, Any]:
        if item_id not in self._eligible():
            return {"found": False}
        return {"error": "repository_unavailable"}

    def list_recent_items(self, limit: int = 20) -> dict[str, Any]:
        if not self._eligible():
            return {"items": []}
        return {"error": "repository_unavailable"}
