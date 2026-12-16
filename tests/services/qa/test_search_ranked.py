"""Ranked search with query hits, optional chat context and related items."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import pytest

from app.config.qa import QAConfig
from app.services.qa import (
    QANotFoundError,
    QARequestError,
    QAUnavailableError,
    QueryAnalysis,
    RankingService,
    SemanticSearcher,
)
from app.services.repository.access_service import RepositoryAccessService
from app.services.repository.browse_models import BrowseQuery
from app.services.repository.browse_service import BrowseService
from app.services.repository.query_models import KnowledgeDetailResponse
from app.services.retrieval.retrieval_models import (
    RetrievalError,
    RetrievalResponse,
    RetrievalResult,
    RetrievalServiceUnavailableError,
)
from app.services.retrieval.retrieval_service import SNIPPET_LENGTH, RetrievalService

NOW = datetime(2026, 12, 16, tzinfo=UTC)
QUERY = QueryAnalysis(question="Find agents", normalized_query="agents", analyzed_at=NOW)


def hit(key, score, *, source=None, digest=None):
    return RetrievalResult(
        knowledge_id=key,
        title=key,
        source_type="rss",
        source_name=source or key,
        relevance_score=score,
        published_at=NOW,
        content_hash=digest,
    )


@pytest.fixture
def stack():
    config = QAConfig(default_top_k=2, max_top_k=3, retrieve_multiplier=2, max_items_per_source=1)
    retrieval = Mock(spec=RetrievalService)
    retrieval.search.return_value = RetrievalResponse(
        query="agents", results=[hit("a", 0.25), hit("b", 0.9), hit("c", 0.5)]
    )
    retrieval.get_related_items.return_value = RetrievalResponse(query="related", results=[])
    access = Mock(spec=RepositoryAccessService)
    access.get_knowledge_item.return_value = KnowledgeDetailResponse(
        id="pin",
        title="Selected item",
        source_type="rss",
        source_name="news",
        content_text="x" * 500,
        content_hash="pinned-hash",
        source_url="https://example.org",
    )
    browse = Mock(spec=BrowseService)
    browse.matching_ids.return_value = frozenset({"pin", "a", "b", "c", "d"})
    ranking = Mock(wraps=RankingService(config, clock=lambda: NOW))
    service = SemanticSearcher(retrieval, browse, access, config, ranking, clock=lambda: NOW)
    return service, retrieval, access, browse, ranking


@pytest.mark.parametrize("limit,expected", [(None, ["b", "c"]), (1, ["b"]), (99, ["b", "c", "a"])])
def test_search_once_then_rank_at_effective_limit(stack, limit, expected):
    service, retrieval, access, _, ranking = stack
    filters = BrowseQuery(source_types=["rss"])
    with patch.object(service, "search", wraps=service.search) as search:
        rows = service.search_ranked(QUERY, filters=filters, top_k=limit)
    search.assert_called_once_with(QUERY, filters=filters, top_k=len(expected))
    assert [r.candidate.knowledge_id for r in rows] == expected
    assert [r.rank for r in rows] == list(range(1, len(expected) + 1))
    assert ranking.rank.call_args.kwargs["top_k"] == len(expected)
    assert retrieval.search.call_args.kwargs["top_k"] == 2 * len(expected)
    access.get_knowledge_item.assert_not_called()
    retrieval.get_related_items.assert_not_called()


@pytest.mark.parametrize("limit", [0, -1, True, 1.5])
def test_invalid_limit_before_context_lookup(stack, limit):
    service, retrieval, access, _, _ = stack
    with pytest.raises(QARequestError):
        service.search_ranked(QUERY, context_knowledge_id="pin", top_k=limit)
    access.get_knowledge_item.assert_not_called()
    retrieval.search.assert_not_called()


def test_missing_context_fails_before_retrieval(stack):
    service, retrieval, access, _, ranking = stack
    access.get_knowledge_item.return_value = None
    with pytest.raises(QANotFoundError):
        service.search_ranked(QUERY, context_knowledge_id="missing")
    access.get_knowledge_item.assert_called_once_with("missing")
    retrieval.search.assert_not_called()
    retrieval.get_related_items.assert_not_called()
    ranking.rank.assert_not_called()


def test_pin_wins_id_collision_and_query_precedes_related(stack):
    service, retrieval, _, _, ranking = stack
    retrieval.search.return_value.results = [hit("pin", 50), hit("a", 0.7)]
    retrieval.get_related_items.return_value.results = [hit("a", 10), hit("pin", 5), hit("d", 0.8)]
    rows = service.search_ranked(QUERY, top_k=10, context_knowledge_id="pin")
    retrieval.get_related_items.assert_called_once_with("pin", top_k=6)
    assert ranking.rank.call_args.kwargs["top_k"] == 4
    assert [c.knowledge_id for c in ranking.rank.call_args.args[0]] == ["pin", "a", "d"]
    assert [(r.rank, r.candidate.knowledge_id) for r in rows] == [(1, "pin"), (2, "d"), (3, "a")]
    assert rows[2].candidate.base_score == 0.7
    pin = rows[0].candidate
    assert (pin.retrieval_method, pin.base_score, pin.content_hash) == (
        "context",
        1.0,
        "pinned-hash",
    )
    assert pin.snippet == "x" * SNIPPET_LENGTH
    assert pin.source_url == "https://example.org"


@pytest.mark.parametrize("limit", [1, 2])
def test_pin_survives_duplicate_hash_full_source_and_higher_scores(stack, limit):
    service, retrieval, _, _, _ = stack
    retrieval.search.return_value.results = [
        hit("a", 8, digest="pinned-hash"),
        hit("b", 7, source="news"),
    ]
    retrieval.get_related_items.return_value.results = [hit("c", 6), hit("d", 5)]
    rows = service.search_ranked(QUERY, context_knowledge_id="pin", top_k=limit)
    assert [(r.rank, r.candidate.knowledge_id) for r in rows] == [(1, "pin"), (2, "c")][:limit]


def test_related_respects_source_and_same_relative_window_as_query(stack):
    service, retrieval, _, browse, _ = stack
    browse.matching_ids.return_value = frozenset({"d"})
    retrieval.get_related_items.return_value.results = [hit("c", 8), hit("d", 0.5)]
    analysis = QueryAnalysis(
        question="agents last 7 days", normalized_query="agents", analyzed_at=NOW, time_range_days=7
    )
    filters = BrowseQuery(source_names=["d"])
    rows = service.search_ranked(analysis, filters=filters, context_knowledge_id="pin")
    assert [r.candidate.knowledge_id for r in rows] == ["pin", "d"]
    assert all(
        call.args[0] == BrowseQuery(source_names=["d"], published_after=NOW - timedelta(days=7))
        for call in browse.matching_ids.call_args_list
    )
    assert filters.published_after is None


def test_related_outage_is_safe_and_degrades_to_pin_and_query(stack, caplog):
    service, retrieval, _, _, _ = stack
    retrieval.get_related_items.side_effect = RetrievalServiceUnavailableError(
        "private provider data"
    )
    rows = service.search_ranked(QUERY, context_knowledge_id="pin")
    assert [r.candidate.knowledge_id for r in rows] == ["pin", "b"]
    assert "Related items unavailable" in caplog.text
    assert "private provider data" not in caplog.text
    assert QUERY.question not in caplog.text


@pytest.mark.parametrize("context", [None, "pin"])
def test_query_outage_never_silently_returns_partial_results(stack, context):
    service, retrieval, _, _, _ = stack
    retrieval.search.side_effect = RetrievalServiceUnavailableError("offline")
    with pytest.raises(QAUnavailableError):
        service.search_ranked(QUERY, context_knowledge_id=context)


def test_other_related_errors_are_not_silenced(stack):
    service, retrieval, _, _, _ = stack
    retrieval.get_related_items.side_effect = RetrievalError("unexpected")
    with pytest.raises(QAUnavailableError):
        service.search_ranked(QUERY, context_knowledge_id="pin")


def test_disjoint_dates_return_only_the_selected_context(stack):
    service, retrieval, _, _, _ = stack
    analysis = QueryAnalysis(
        question="agents last 7 days", normalized_query="agents", analyzed_at=NOW, time_range_days=7
    )
    rows = service.search_ranked(
        analysis,
        filters=BrowseQuery(published_before=NOW - timedelta(days=8)),
        context_knowledge_id="pin",
    )
    assert [(r.rank, r.candidate.knowledge_id) for r in rows] == [(1, "pin")]
    retrieval.search.assert_not_called()
    retrieval.get_related_items.assert_not_called()


def test_injected_ranker_can_place_pin_in_extra_slot(stack):
    service, _, _, _, ranking = stack
    policy = RankingService(QAConfig(), clock=lambda: NOW)

    def pin_last(candidates, analysis, *, top_k):
        ranked = policy.rank(candidates, analysis, top_k=top_k)
        return ranked[1:] + ranked[:1]

    ranking.rank.side_effect = pin_last
    rows = service.search_ranked(QUERY, context_knowledge_id="pin")
    assert [(r.rank, r.candidate.knowledge_id) for r in rows] == [(1, "pin"), (2, "b")]
