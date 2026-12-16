"""Ranking must be repeatable even when tied retrieval hits change order."""

from datetime import UTC, datetime
from itertools import permutations
from unittest.mock import Mock

from app.config.qa import QAConfig
from app.services.qa import QueryAnalysis, RankingService, SemanticSearcher
from app.services.retrieval.retrieval_models import RetrievalResponse, RetrievalResult


def test_repeated_and_permuted_searches_are_identical():
    now = datetime(2026, 12, 16, tzinfo=UTC)
    analysis = QueryAnalysis(question="agents", normalized_query="agents", analyzed_at=now)
    config = QAConfig(max_items_per_source=2)
    retrieval, browse = Mock(), Mock()
    browse.matching_ids.return_value = frozenset("abcd")
    hits = [
        RetrievalResult(
            knowledge_id=key,
            title=key,
            relevance_score=0.5,
            source_name="news",
            source_type="rss",
            published_at=now,
            content_hash="duplicate" if key in "ab" else None,
        )
        for key in "abcd"
    ]
    response = RetrievalResponse(query="agents", results=hits)
    retrieval.search.return_value = response
    service = SemanticSearcher(
        retrieval, browse, Mock(), config, RankingService(config, clock=lambda: now)
    )
    expected = service.search_ranked(analysis)
    assert [(r.rank, r.candidate.knowledge_id) for r in expected] == [(1, "a"), (2, "c")]
    for order in permutations(hits):
        response.results = list(order)
        assert service.search_ranked(analysis) == expected
