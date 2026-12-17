"""Only validated search constraints cross the model boundary."""

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.services.qa import Candidate, QueryAnalysis, QueryAnalysisOutput, RankedCandidate

NOW = datetime(2026, 12, 16, tzinfo=UTC)


def test_analysis_cleans_terms_and_filters_unsupported_sources():
    analysis = QueryAnalysis(
        question="  Find AI articles  ",
        normalized_query=" AI news ",
        keywords=[" AI ", "ai", " ", "Tin Tức", "Tin tức"],
        source_types=["web", "rss", "rss", "github"],
        analyzed_at=NOW,
    )
    assert analysis.normalized_query == "AI news"
    assert analysis.keywords == ["ai", "tin tức"]
    assert analysis.source_types == ["rss", "github"]
    assert analysis.used_fallback is False


@pytest.mark.parametrize(
    "override",
    [
        {"confidence": -0.1},
        {"confidence": 1.1},
        {"normalized_query": "  "},
        {"normalized_query": "a" * 1001},
        {"analyzed_at": NOW.replace(tzinfo=None)},
        {"time_range_days": 0},
        {"unknown": 1},
    ],
)
def test_invalid_analysis_rejected(override):
    data = {"question": "AI", "normalized_query": "AI", "analyzed_at": NOW}
    with pytest.raises(ValidationError):
        QueryAnalysis.model_validate({**data, **override})


@pytest.mark.parametrize(
    "override",
    [
        {"question": "replace user input"},
        {"used_fallback": True},
        {"analyzed_at": NOW},
        {"intent": "answer"},
        {"entities": ["entity"] * 9},
        {"keywords": ["word"] * 9},
        {"time_range_days": 3651},
        {"source_types": ["rss"] * 5},
        {"confidence": float("inf")},
    ],
)
def test_provider_contract_rejects_extra_fields_and_invalid_values(override):
    with pytest.raises(ValidationError):
        QueryAnalysisOutput.model_validate({"normalized_query": "AI", "confidence": 1, **override})


def test_ranking_contract_keeps_raw_score_separate_and_frozen():
    item = Candidate("id", "Title", None, "rss", "News", None, "Excerpt", 2.5, "hybrid")
    result = RankedCandidate(item, 1.0, 0.0, 0.75, 1)
    assert result.candidate.base_score == 2.5
    assert result.candidate.content_hash is None
    with pytest.raises(FrozenInstanceError):
        item.title = "Changed"
    with pytest.raises(FrozenInstanceError):
        result.rank = 2
