"""Selection from ranked QA hits before fetching full article text."""

from dataclasses import replace

from app.config.qa import QAConfig
from app.services.qa.context_selector import ContextSelector
from app.services.qa.models import Candidate, RankedCandidate


def ranked_item(rank: int, score: float = 0.5) -> RankedCandidate:
    candidate = Candidate(
        knowledge_id=f"id-{rank}",
        title=f"Article {rank}",
        source_url=None,
        source_type="rss",
        source_name="news",
        published_at=None,
        snippet="",
        base_score=score,
        retrieval_method="hybrid",
    )
    return RankedCandidate(candidate, score, 0.0, score, rank)


def test_empty_input():
    assert ContextSelector(QAConfig()).select([]) == []


def test_caps_selection_without_mutating_the_input():
    ranked = [ranked_item(rank) for rank in range(1, 11)]
    original = ranked.copy()
    selector = ContextSelector(QAConfig(max_context_items=8))
    assert selector.select(ranked) == original[:8]
    assert ranked == original


def test_first_occurrence_wins_and_duplicates_do_not_consume_slots():
    first = ranked_item(1)
    duplicate = replace(first, rank=2, final_score=0.9)
    third = ranked_item(3)
    rows = [first, duplicate, third, ranked_item(4)]
    assert ContextSelector(QAConfig(max_context_items=2)).select(rows) == [first, third]


def test_nonpositive_scores_do_not_consume_slots_or_change_rank():
    rows = [ranked_item(1, 0), ranked_item(2, 0.7), ranked_item(3, -0.1), ranked_item(4, 0.2)]
    selected = ContextSelector(QAConfig(max_context_items=2)).select(rows)
    assert selected == [rows[1], rows[3]]
    assert [row.rank for row in selected] == [2, 4]


def test_all_zero_scores_keep_only_the_first_hit():
    rows = [ranked_item(rank, 0.0) for rank in range(1, 4)]
    assert ContextSelector(QAConfig()).select(rows) == [rows[0]]
