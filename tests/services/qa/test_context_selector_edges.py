"""Order and score edge cases at the ranking-to-context boundary."""

from dataclasses import replace

from app.config.qa import QAConfig
from app.services.qa.context_selector import ContextSelector
from tests.services.qa.test_context_selector import ranked_item


def test_single_zero_score_is_still_available_for_context():
    hit = ranked_item(1, 0.0)
    assert ContextSelector(QAConfig()).select([hit]) == [hit]


def test_repeated_id_keeps_original_rank_and_object():
    first = ranked_item(1)
    second = replace(first, rank=2)
    selected = ContextSelector(QAConfig()).select([first, second])
    assert len(selected) == 1
    assert selected[0] is first


def test_one_slot_goes_to_first_eligible_hit():
    rows = [ranked_item(1, 0.0), ranked_item(2), ranked_item(3)]
    assert ContextSelector(QAConfig(max_context_items=1)).select(rows) == [rows[1]]


def test_unsorted_input_preserves_physical_order_and_original_ranks():
    rows = [ranked_item(rank) for rank in (3, 1, 2)]
    selector = ContextSelector(QAConfig())
    selected = selector.select(rows)
    assert [row.rank for row in selected] == [3, 1, 2]
    assert selected == selector.select(rows)
    assert selected is not rows
    assert [row.rank for row in rows] == [3, 1, 2]


def test_deduplication_precedes_score_filtering():
    first = ranked_item(1, 0.0)
    later = replace(first, rank=2, final_score=0.8)
    third = ranked_item(3, 0.1)
    assert ContextSelector(QAConfig()).select([first, later, third]) == [third]


def test_nonpositive_pool_keeps_first_hit_even_when_scores_are_negative():
    hits = [ranked_item(1, -0.1), ranked_item(2, -0.2)]
    assert ContextSelector(QAConfig()).select(hits) == [hits[0]]
