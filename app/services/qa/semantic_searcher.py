"""Hybrid candidate retrieval for QA, before context ranking."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from app.config.qa import QAConfig
from app.services.qa.models import Candidate, QARequestError, QAUnavailableError, QueryAnalysis
from app.services.repository.access_service import RepositoryAccessService
from app.services.repository.browse_models import BrowseQuery
from app.services.repository.browse_service import BrowseService
from app.services.retrieval.filter_models import MetadataFilter
from app.services.retrieval.retrieval_models import (
    RetrievalError,
    RetrievalQueryTooLongError,
    RetrievalResult,
)
from app.services.retrieval.retrieval_service import RetrievalService


class SemanticSearcher:
    """Retrieve live knowledge objects through the shared hybrid search service."""

    def __init__(
        self,
        retrieval: RetrievalService,
        browse: BrowseService,
        access: RepositoryAccessService,
        config: QAConfig,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._retrieval = retrieval
        self._browse = browse
        self._access = access
        self._config = config
        self._clock = clock or (lambda: datetime.now(UTC))

    def search(
        self,
        analysis: QueryAnalysis,
        *,
        filters: BrowseQuery | None = None,
        top_k: int | None = None,
    ) -> list[Candidate]:
        """Return up to the multiplied limit in retrieval order, preserving raw scores."""
        if top_k is not None and (type(top_k) is not int or top_k < 1):
            raise QARequestError("top_k must be a positive integer")
        limit = min(top_k or self._config.default_top_k, self._config.max_top_k)
        fetch_k = limit * self._config.retrieve_multiplier

        eligible = self._eligible_query(analysis, filters or BrowseQuery())
        if eligible is None:
            return []

        try:
            candidate_ids = self._browse.matching_ids(eligible)
            if not candidate_ids:
                return []
            response = self._retrieval.search(
                query=analysis.normalized_query or analysis.question,
                metadata_filter=self._build_filter(analysis, eligible),
                top_k=fetch_k,
                method="hybrid",
                candidate_ids=candidate_ids,
            )
        except RetrievalQueryTooLongError as exc:
            raise QARequestError("Search query is too long") from exc
        except RetrievalError as exc:
            raise QAUnavailableError("Retrieval is unavailable") from exc

        return [
            self._to_candidate(row) for row in response.results if row.knowledge_id in candidate_ids
        ][:fetch_k]

    def _eligible_query(self, analysis: QueryAnalysis, filters: BrowseQuery) -> BrowseQuery | None:
        """Share a single time window across both branches. None means no overlap."""
        if filters.published_after is not None or analysis.time_range_days is None:
            return filters

        now = self._clock()
        if now.utcoffset() is None:
            raise ValueError("Search clock must be timezone-aware")
        after = now.astimezone(UTC) - timedelta(days=analysis.time_range_days)
        if filters.published_before is not None and after > filters.published_before:
            return None
        return filters.model_copy(update={"published_after": after})

    @staticmethod
    def _build_filter(analysis: QueryAnalysis, filters: BrowseQuery) -> MetadataFilter | None:
        # Only explicit source filters restrict results. Multi-source OR is handled by browse.
        sources = filters.source_types
        metadata = MetadataFilter(
            source_type=sources[0] if len(sources) == 1 else None,
            topics=analysis.keywords[:5] or filters.topics or None,
            entities=[name for name in analysis.entities if len(name) >= 2] or None,
            published_after=filters.published_after,
            published_before=filters.published_before,
        )
        return None if metadata.is_empty() else metadata

    @staticmethod
    def _to_candidate(result: RetrievalResult) -> Candidate:
        return Candidate(
            knowledge_id=result.knowledge_id,
            title=result.title,
            source_url=result.source_url,
            source_type=result.source_type,
            source_name=result.source_name,
            published_at=result.published_at,
            snippet=result.content_snippet,
            base_score=result.relevance_score,
            retrieval_method=result.retrieval_method,
            content_hash=result.content_hash,
        )
