"""Hybrid candidate retrieval and context ranking for QA."""

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from app.config.qa import QAConfig
from app.models.read_scope import ReadScope, scoped
from app.services.qa.models import (
    Candidate,
    QANotFoundError,
    QARequestError,
    QAUnavailableError,
    QueryAnalysis,
    RankedCandidate,
)
from app.services.qa.ranking import RankingService
from app.services.repository.access_service import RepositoryAccessService
from app.services.repository.browse_models import BrowseQuery
from app.services.repository.browse_service import BrowseService
from app.services.retrieval.filter_models import MetadataFilter
from app.services.retrieval.retrieval_models import (
    RetrievalError,
    RetrievalQueryTooLongError,
    RetrievalResult,
    RetrievalServiceUnavailableError,
)
from app.services.retrieval.retrieval_service import SNIPPET_LENGTH, RetrievalService

logger = logging.getLogger(__name__)


class SemanticSearcher:
    """Retrieve live knowledge objects through the shared hybrid search service."""

    def __init__(
        self,
        retrieval: RetrievalService,
        browse: BrowseService,
        access: RepositoryAccessService,
        config: QAConfig,
        ranking: RankingService,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._retrieval = retrieval
        self._browse = browse
        self._access = access
        self._config = config
        self._ranking = ranking
        self._clock = clock or (lambda: datetime.now(UTC))

    def search(
        self,
        analysis: QueryAnalysis,
        *,
        filters: BrowseQuery | None = None,
        top_k: int | None = None,
        scope: ReadScope | None = None,
    ) -> list[Candidate]:
        """Return up to the multiplied limit in retrieval order, preserving raw scores."""
        limit = self._limit(top_k)
        fetch_k = limit * self._config.retrieve_multiplier

        eligible = self._eligible_query(analysis, filters or BrowseQuery())
        if eligible is None:
            return []

        try:
            candidate_ids = self._browse.matching_ids(eligible, **scoped(scope))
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

    def search_ranked(
        self,
        analysis: QueryAnalysis,
        *,
        filters: BrowseQuery | None = None,
        top_k: int | None = None,
        scope: ReadScope | None = None,
        context_knowledge_id: str | None = None,
    ) -> list[RankedCandidate]:
        """Rank query hits and keep the selected chat item in the first slot."""
        limit = self._limit(top_k)
        if context_knowledge_id is None:
            hits = self.search(analysis, filters=filters, top_k=limit, **scoped(scope))
            return self._ranking.rank(hits, analysis, top_k=limit)

        pinned = self._context_candidate(context_knowledge_id, scope)
        # Resolve relative dates once so query and related hits use identical bounds.
        eligible = self._eligible_query(analysis, filters or BrowseQuery())
        merged = {pinned.knowledge_id: pinned}
        if eligible is not None:
            for hit in self.search(analysis, filters=eligible, top_k=limit, **scoped(scope)):
                merged.setdefault(hit.knowledge_id, hit)
            for hit in self._related(pinned.knowledge_id, eligible, limit, scope):
                merged.setdefault(hit.knowledge_id, hit)

        ranked = self._ranking.rank(list(merged.values()), analysis, top_k=limit + 1)
        # Keep the order of all other results even with a different injected ranker.
        ranked = sorted(ranked, key=lambda row: row.candidate.knowledge_id != pinned.knowledge_id)
        return [replace(row, rank=i) for i, row in enumerate(ranked[:limit], start=1)]

    def _context_candidate(self, knowledge_id: str, scope: ReadScope | None = None) -> Candidate:
        detail = self._access.get_knowledge_item(knowledge_id)
        if detail is None or (
            scope is not None and not scope.allows(detail.source_type, detail.source_name)
        ):
            raise QANotFoundError("Context knowledge item not found")
        return Candidate(
            knowledge_id=detail.id,
            title=detail.title,
            source_url=detail.source_url,
            source_type=detail.source_type,
            source_name=detail.source_name,
            published_at=detail.published_at,
            snippet=detail.content_text[:SNIPPET_LENGTH],
            base_score=1.0,
            retrieval_method="context",
            content_hash=detail.content_hash,
        )

    def _related(
        self, knowledge_id: str, filters: BrowseQuery, limit: int, scope: ReadScope | None = None
    ) -> list[Candidate]:
        fetch_k = limit * self._config.retrieve_multiplier
        try:
            allowed = (
                self._browse.matching_ids(filters, **scoped(scope))
                if scope is not None or filters != BrowseQuery()
                else None
            )
            if allowed == frozenset():
                return []
            response = self._retrieval.get_related_items(
                knowledge_id,
                top_k=fetch_k,
                **({"candidate_ids": allowed} if allowed is not None else {}),
            )
        except RetrievalServiceUnavailableError:
            logger.warning("Related items unavailable for QA context")
            return []
        except RetrievalError as exc:
            raise QAUnavailableError("Retrieval is unavailable") from exc

        rows = response.results[:fetch_k]
        if allowed is not None:
            rows = [row for row in rows if row.knowledge_id in allowed]
        return [self._to_candidate(row) for row in rows]

    def _limit(self, top_k: int | None) -> int:
        if top_k is not None and (type(top_k) is not int or top_k < 1):
            raise QARequestError("top_k must be a positive integer")
        return min(top_k or self._config.default_top_k, self._config.max_top_k)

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
