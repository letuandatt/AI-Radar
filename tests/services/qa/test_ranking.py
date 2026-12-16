"""Scoring, duplicate selection and diversity for QA candidates."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from math import exp
from unittest.mock import Mock

import pytest

from app.config.qa import QAConfig
from app.services.qa.models import Candidate, QueryAnalysis
from app.services.qa.ranking import RankingService

NOW = datetime(2026, 12, 16, tzinfo=UTC)
QUERY = QueryAnalysis(question="Find agents", normalized_query="agents", analyzed_at=NOW)


def item(key, score=1.0, **changes):
    return replace(Candidate(key, key, None, "rss", key, NOW, "", score, "hybrid"), **changes)


def rank(items, top_k=8, **config):
    return RankingService(QAConfig(**config), clock=lambda: NOW).rank(items, QUERY, top_k=top_k)


def test_hash_winner_selected_before_normalization():
    winner = item("winner", 2, content_hash="shared", published_at=None)
    rows = rank([item("loser", -100, content_hash="shared"), item("other", 1), winner])
    assert [row.candidate for row in rows] == [winner, item("other", 1)]
    assert [row.relevance_score for row in rows] == [1.0, 0.0]


def test_title_fallback_normalizes_case_and_punctuation_within_source():
    old = item("old", title=" Straße -- AI! ", source_name="news", published_at=None)
    new = item("new", title="STRASSE ai", source_name="news")
    other = replace(new, knowledge_id="other", source_name="other")
    hashed = replace(old, knowledge_id="hashed", content_hash="distinct")
    assert [row.candidate for row in rank([old, other, hashed, new])] == [new, other, hashed]


def test_duplicate_ties_prefer_newer_then_smallest_id():
    a = item("a", content_hash="same")
    b = replace(a, knowledge_id="b")
    older = replace(a, knowledge_id="0", published_at=NOW - timedelta(seconds=1))
    assert [row.candidate for row in rank([b, older, a])] == [a]
    assert rank([a, b, older]) == rank([older, b, a])


def test_normalization_weights_and_freshness_decay_use_one_clock_sample():
    clock = Mock(return_value=NOW.astimezone(timezone(timedelta(hours=7))))
    service = RankingService(
        QAConfig(
            weight_relevance=0.6,
            weight_freshness=0.4,
            freshness_decay_days=10,
            freshness_max_boost=0.5,
        ),
        clock=clock,
    )
    items = [
        item("low", -3),
        item("mid", -1, published_at=NOW - timedelta(days=5)),
        item("high", 1, published_at=NOW - timedelta(days=10)),
    ]
    rows = service.rank(items, QUERY, top_k=3)
    clock.assert_called_once_with()
    assert [row.candidate for row in rows] == items[::-1]
    assert [row.relevance_score for row in rows] == [1.0, 0.5, 0.0]
    assert [row.freshness_score for row in rows] == pytest.approx([0, exp(-0.5), 1])
    assert [row.final_score for row in rows] == pytest.approx([0.6, 0.3 + 0.4 * exp(-0.5), 0.4])


def test_equal_scores_and_missing_dates():
    rows = rank(
        [
            item("unknown", published_at=None),
            item("old", published_at=NOW - timedelta(days=4)),
            item("new"),
        ]
    )
    assert [row.candidate.knowledge_id for row in rows] == ["new", "old", "unknown"]
    assert all(row.relevance_score == 1.0 for row in rows)
    assert rows[0].final_score > rows[1].final_score > rows[2].final_score
    assert rows[2].freshness_score == 0


def test_disabled_boost_uses_timestamp_then_id_for_ties():
    rows = rank(
        [
            item("a", published_at=None),
            item("d"),
            item("c", published_at=NOW.replace(tzinfo=None)),
            item("b", published_at=NOW - timedelta(microseconds=1)),
        ],
        freshness_max_boost=0,
    )
    assert [row.candidate.knowledge_id for row in rows] == ["c", "d", "b", "a"]
    assert all(row.freshness_score == 0 and row.final_score == 0.75 for row in rows)


def test_source_cap_skips_excess_and_fills_limit_without_mutating_input():
    items = [item(str(n), n, source_name="team") for n in range(3)]
    items.extend([item("github", -1, source_name="team", source_type="github"), item("more", -2)])
    original = items.copy()
    rows = rank(items, top_k=3, max_items_per_source=2)
    assert [(r.rank, r.candidate.knowledge_id) for r in rows] == [(1, "2"), (2, "1"), (3, "github")]
    assert items == original


def test_empty_pool_and_zero_limit():
    assert rank([]) == []
    assert rank([item("a")], top_k=0) == []


def test_rejects_naive_clock():
    service = RankingService(QAConfig(), clock=lambda: NOW.replace(tzinfo=None))
    with pytest.raises(ValueError, match="timezone-aware"):
        service.rank([item("a")], QUERY, top_k=1)
