"""Assembly with live detail responses and no provider calls."""

from dataclasses import FrozenInstanceError
from hashlib import sha256
from unittest.mock import Mock, call

import pytest

from app.config.qa import QAConfig
from app.services.qa.context_assembler import ContextAssembler
from app.services.qa.models import QANotFoundError
from app.services.repository.access_service import RepositoryAccessService
from app.services.repository.query_models import KnowledgeDetailResponse
from tests.services.qa.test_context_selector import ranked_item


def article(number, text="Full article body."):
    return KnowledgeDetailResponse(
        id=f"id-{number}",
        title=f"Live article {number}",
        source_name="publisher",
        source_type="rss",
        source_url=f"https://example.org/{number}",
        content_text=text,
        content_hash=f"hash-{number}",
        metadata={"summary": "Never use this as evidence."},
    )


def assembler_for(*details, **limits):
    access = Mock(spec=RepositoryAccessService)
    access.get_knowledge_item.side_effect = {doc.id: doc for doc in details}.get
    return ContextAssembler(access, QAConfig(**limits)), access


def test_live_text_scores_sequential_labels_and_hash_are_stable():
    first, second = article(1, "  Tiếng Việt.\r\n\r\n\r\nNext. "), article(2)
    assembler, _ = assembler_for(first, second)
    selected = [ranked_item(1), ranked_item(2)]
    pack = assembler.assemble(selected, question="Why?")
    assert pack == assembler.assemble(selected, question="Why?")
    assert pack.question == "Why?"
    assert [b.label for b in pack.blocks] == ["K1", "K2"]
    block = pack.blocks[0]
    assert block.title == first.title
    assert block.text == "Tiếng Việt.\n\nNext."
    assert block.chars == len(block.text)
    assert block.final_score == selected[0].final_score
    assert block.relevance_score == selected[0].relevance_score
    assert pack.total_chars == sum(len(b.text) for b in pack.blocks)
    expected = "id-1:Tiếng Việt.\n\nNext.\x00id-2:Full article body."
    assert pack.context_hash == sha256(expected.encode()).hexdigest()
    second.content_text = "Revised."
    assert assembler.assemble(selected, question="Why?").context_hash != pack.context_hash
    with pytest.raises(FrozenInstanceError):
        block.text = "replace"
    with pytest.raises(FrozenInstanceError):
        pack.blocks = ()


def test_clip_per_item_and_stop_reading_when_less_than_200_chars_remain():
    assembler, access = assembler_for(
        article(1, "words " * 400), article(2), max_context_chars=1000, chars_per_item=850
    )
    pack = assembler.assemble([ranked_item(1), ranked_item(2)], question="Q")
    assert pack.blocks[0].text.endswith(" …")
    assert 800 < pack.total_chars <= 850
    assert (pack.requested_items, pack.dropped_items) == (2, 1)
    access.get_knowledge_item.assert_called_once_with("id-1")


def test_missing_empty_and_uncitable_records_do_not_leave_label_gaps():
    no_url = article(3)
    no_url.source_url = None
    assembler, _ = assembler_for(article(2, " \n "), no_url, article(4))
    pack = assembler.assemble([ranked_item(i) for i in range(1, 5)], question="Q")
    assert [(b.label, b.knowledge_id) for b in pack.blocks] == [("K1", "id-4")]
    assert (pack.requested_items, pack.dropped_items) == (4, 3)


def test_empty_context_is_a_valid_result():
    assembler, access = assembler_for()
    pack = assembler.assemble([], question="Q")
    assert pack.is_empty() and pack.blocks == ()
    assert pack.total_chars == pack.requested_items == pack.dropped_items == 0
    assert pack.context_hash == sha256(b"").hexdigest()
    access.get_knowledge_item.assert_not_called()


def test_existing_pin_moves_first_without_mutating_inputs_or_fetching_twice():
    pin = article(2)
    original = pin.model_copy(deep=True)
    assembler, access = assembler_for(article(1), pin)
    rows = [ranked_item(1), ranked_item(2, 0.2)]
    before = rows.copy()
    pack = assembler.assemble(rows, question="Q", pinned_knowledge_id="id-2")
    assert [b.knowledge_id for b in pack.blocks] == ["id-2", "id-1"]
    assert pack.blocks[0].final_score == 0.2
    assert access.get_knowledge_item.call_args_list == [call("id-2"), call("id-1")]
    assert rows == before and pin == original


def test_restore_unselected_pin_with_one_read_even_at_item_limit():
    assembler, access = assembler_for(article(1), article(2), max_context_items=1)
    pack = assembler.assemble([ranked_item(1)], question="Q", pinned_knowledge_id="id-2")
    assert len(pack.blocks) == 1
    block = pack.blocks[0]
    assert (block.label, block.knowledge_id) == ("K1", "id-2")
    assert block.relevance_score == block.final_score == 1.0
    assert (pack.requested_items, pack.dropped_items) == (1, 1)
    access.get_knowledge_item.assert_called_once_with("id-2")


@pytest.mark.parametrize("selected", [[], [ranked_item(1)]])
def test_deleted_pin_is_an_explicit_error(selected):
    assembler, _ = assembler_for()
    with pytest.raises(QANotFoundError):
        assembler.assemble(selected, question="Q", pinned_knowledge_id="id-1")


@pytest.mark.parametrize("field", ["content_text", "source_url"])
def test_unusable_pin_is_dropped_and_next_valid_item_becomes_k1(field):
    pin = article(2)
    setattr(pin, field, "")
    assembler, _ = assembler_for(article(1), pin)
    pack = assembler.assemble([ranked_item(1)], question="Q", pinned_knowledge_id="id-2")
    assert [(b.label, b.knowledge_id) for b in pack.blocks] == [("K1", "id-1")]
    assert pack.dropped_items == 1
