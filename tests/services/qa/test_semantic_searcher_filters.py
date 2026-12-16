"""Check the constraints sent to the repository and to vector search."""

from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app.config.qa import QAConfig
from app.services.qa.models import QueryAnalysis
from app.services.qa.ranking import RankingService
from app.services.qa.semantic_searcher import SemanticSearcher
from app.services.repository.browse_models import BrowseQuery
from app.services.repository.browse_service import BrowseService
from app.services.retrieval.filter_models import MetadataFilter
from app.services.retrieval.retrieval_models import RetrievalResponse
from app.services.retrieval.retrieval_service import RetrievalService

NOW = datetime(2026, 12, 8, 6, 0, tzinfo=timezone(timedelta(hours=7)))


def analysis(**kwargs):
    return QueryAnalysis(
        question="OpenAI and X last 7 days", normalized_query="OpenAI", analyzed_at=NOW, **kwargs
    )


@pytest.fixture
def stack():
    browse = Mock(spec=BrowseService)
    browse.matching_ids.return_value = frozenset({"eligible"})
    retrieval = Mock(spec=RetrievalService)
    retrieval.search.return_value = RetrievalResponse(query="OpenAI")
    service = SemanticSearcher(
        retrieval, browse, Mock(), QAConfig(), Mock(spec=RankingService), clock=lambda: NOW
    )
    return service, browse, retrieval


@pytest.mark.parametrize(
    "sources, expected", [([], None), (["github"], "github"), (["github", "rss"], None)]
)
def test_only_explicit_single_source_becomes_vector_filter(stack, sources, expected):
    service, browse, retrieval = stack
    query = BrowseQuery(source_types=sources, source_names=["team"])
    service.search(analysis(source_types=["huggingface"]), filters=query)
    browse.matching_ids.assert_called_once_with(query)
    args = retrieval.search.call_args.kwargs
    assert args["candidate_ids"] == frozenset({"eligible"})
    assert args["metadata_filter"] == (MetadataFilter(source_type=expected) if expected else None)


def test_topics_and_entities_stay_separate(stack):
    service, browse, retrieval = stack
    explicit = BrowseQuery(topics=["official"])
    terms = ["one", "two", "three", "four", "five", "six"]
    service.search(analysis(keywords=terms, entities=["OpenAI", "X"]), filters=explicit)
    assert retrieval.search.call_args.kwargs["metadata_filter"] == MetadataFilter(
        topics=terms[:5], entities=["OpenAI"]
    )
    browse.matching_ids.assert_called_once_with(explicit)


def test_empty_keywords_use_explicit_topics_and_no_empty_lists(stack):
    service, _, retrieval = stack
    service.search(analysis(entities=["X"]), filters=BrowseQuery(topics=["AI"]))
    assert retrieval.search.call_args.kwargs["metadata_filter"] == MetadataFilter(topics=["AI"])
    service.search(analysis(entities=["X"]))
    assert retrieval.search.call_args.kwargs["metadata_filter"] is None


@pytest.mark.parametrize(
    "filters", [None, BrowseQuery(source_names=["team"], published_before=NOW)]
)
def test_lookback_is_shared_with_bm25_without_mutating_input(stack, filters):
    service, browse, retrieval = stack
    service.search(analysis(time_range_days=7), filters=filters)
    after = NOW.astimezone(UTC) - timedelta(days=7)
    effective = browse.matching_ids.call_args.args[0]
    metadata = retrieval.search.call_args.kwargs["metadata_filter"]
    assert effective.published_after == metadata.published_after == after
    assert effective.published_after.utcoffset() == timedelta(0)
    if filters:
        assert filters.published_after is None
        assert effective.source_names == filters.source_names
        assert effective.published_before == metadata.published_before == NOW


def test_explicit_dates_override_inferred_window(stack):
    service, browse, retrieval = stack
    lower = NOW - timedelta(days=14)
    explicit = BrowseQuery(published_after=lower, published_before=NOW)
    service.search(analysis(time_range_days=7), filters=explicit)
    browse.matching_ids.assert_called_once_with(explicit)
    assert retrieval.search.call_args.kwargs["metadata_filter"] == MetadataFilter(
        published_after=lower, published_before=NOW
    )


def test_disjoint_date_ranges_skip_both_backends(stack):
    service, browse, retrieval = stack
    earlier = BrowseQuery(published_before=NOW - timedelta(days=8))
    assert service.search(analysis(time_range_days=7), filters=earlier) == []
    browse.matching_ids.assert_not_called()
    retrieval.search.assert_not_called()


def test_naive_dates_are_not_interpreted_in_server_local_time():
    naive = NOW.replace(tzinfo=None)
    with pytest.raises(ValidationError):
        BrowseQuery(published_after=naive)
    service = SemanticSearcher(
        Mock(), Mock(), Mock(), QAConfig(), Mock(spec=RankingService), clock=lambda: naive
    )
    with pytest.raises(ValueError, match="timezone-aware"):
        service.search(analysis(time_range_days=7))
