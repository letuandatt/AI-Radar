"""Contract tests for candidate retrieval without live providers."""

from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from app.config.qa import QAConfig
from app.services.qa.models import Candidate, QARequestError, QAUnavailableError, QueryAnalysis
from app.services.qa.ranking import RankingService
from app.services.qa.semantic_searcher import SemanticSearcher
from app.services.repository.access_service import RepositoryAccessService
from app.services.repository.browse_models import BrowseQuery
from app.services.repository.browse_service import BrowseService
from app.services.retrieval.retrieval_models import (
    RetrievalError,
    RetrievalQueryTooLongError,
    RetrievalResponse,
    RetrievalResult,
    RetrievalServiceUnavailableError,
)
from app.services.retrieval.retrieval_service import RetrievalService

NOW = datetime(2026, 12, 16, tzinfo=UTC)
ANALYSIS = QueryAnalysis(question="Find agents", normalized_query="agents", analyzed_at=NOW)


@pytest.fixture
def search_stack():
    retrieval = Mock(spec=RetrievalService)
    retrieval.search.return_value = RetrievalResponse(query="agents")
    browse = Mock(spec=BrowseService)
    browse.matching_ids.return_value = frozenset({"a", "b"})
    access = Mock(spec=RepositoryAccessService)
    return (
        SemanticSearcher(retrieval, browse, access, QAConfig(), Mock(spec=RankingService)),
        retrieval,
        browse,
        access,
    )


def test_preserves_order_provenance_and_raw_scores_without_extra_reads(search_stack):
    service, retrieval, browse, access = search_stack
    row = RetrievalResult(
        knowledge_id="b",
        title="Agent tools",
        source_type="github",
        source_name="team",
        source_url=None,
        published_at=NOW,
        content_snippet="Some text",
        content_hash="digest",
        relevance_score=2.5,
        retrieval_method="keyword",
    )
    second = RetrievalResult(knowledge_id="a", title="Agents", source_url="https://example.org")
    retrieval.search.return_value = RetrievalResponse(query="agents", results=[row, second])
    results = service.search(ANALYSIS)
    assert [r.knowledge_id for r in results] == ["b", "a"]
    assert results[0] == Candidate(
        "b", "Agent tools", None, "github", "team", NOW, "Some text", 2.5, "keyword", "digest"
    )
    assert results[1].source_url == "https://example.org"
    assert results[1].content_hash is None
    assert "content_hash" not in row.model_dump(mode="json")
    access.get_knowledge_item.assert_not_called()
    browse.matching_ids.assert_called_once_with(BrowseQuery())
    retrieval.search.assert_called_once_with(
        query="agents",
        metadata_filter=None,
        top_k=24,
        method="hybrid",
        candidate_ids=frozenset({"a", "b"}),
    )


def test_empty_eligibility_avoids_search(search_stack):
    service, retrieval, browse, _ = search_stack
    browse.matching_ids.return_value = frozenset()
    assert service.search(ANALYSIS, filters=BrowseQuery(topics=["missing"])) == []
    retrieval.search.assert_not_called()


@pytest.mark.parametrize(("top_k", "requested"), [(None, 24), (1, 3), (20, 60), (9999, 60)])
def test_fetch_limit_is_bounded_before_search(search_stack, top_k, requested):
    service, retrieval, _, _ = search_stack
    assert service.search(ANALYSIS, top_k=top_k) == []
    assert retrieval.search.call_args.kwargs["top_k"] == requested


@pytest.mark.parametrize("value", [False, True, 0, -1, 2.5])
def test_invalid_limits_fail_before_work(search_stack, value):
    service, retrieval, browse, _ = search_stack
    with pytest.raises(QARequestError):
        service.search(ANALYSIS, top_k=value)
    browse.matching_ids.assert_not_called()
    retrieval.search.assert_not_called()


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (RetrievalQueryTooLongError(1001), QARequestError),
        (RetrievalServiceUnavailableError("private provider"), QAUnavailableError),
        (RetrievalError("private credentials"), QAUnavailableError),
    ],
)
def test_search_errors_are_safe_and_distinct_from_zero_hits(search_stack, failure, expected):
    service, retrieval, _, _ = search_stack
    retrieval.search.side_effect = failure
    with pytest.raises(expected) as error:
        service.search(ANALYSIS)
    assert "private" not in str(error.value)


def test_never_returns_ineligible_or_excess_rows(search_stack):
    _, retrieval, browse, access = search_stack
    config = QAConfig(default_top_k=1, retrieve_multiplier=1)
    service = SemanticSearcher(retrieval, browse, access, config, Mock(spec=RankingService))
    retrieval.search.return_value = RetrievalResponse(
        query="agents",
        results=[RetrievalResult(knowledge_id=k, title=k) for k in ("old", "b", "a")],
    )
    assert [item.knowledge_id for item in service.search(ANALYSIS)] == ["b"]
    assert retrieval.search.call_args.kwargs["top_k"] == 1
