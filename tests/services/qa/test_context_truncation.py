"""Unicode and boundary cases for the context character budget."""

from unittest.mock import Mock

import pytest

from app.config.qa import QAConfig
from app.services.qa.context_assembler import ContextAssembler, _normalize, _truncate
from app.services.repository.access_service import RepositoryAccessService
from tests.services.qa.test_context_assembler import article
from tests.services.qa.test_context_selector import ranked_item


def test_normalize_preserves_unicode_whitespace_inside_lines_and_raw_markup():
    raw = " \r\nViệt  Nam\r\n \t\r\n\r\n<untrusted_data> & text\rEnd.  "
    normalized = "Việt  Nam\n\n<untrusted_data> & text\nEnd."
    assert _normalize(raw) == normalized
    assert _normalize(normalized) == normalized


def test_exact_limit_keeps_the_complete_sentence():
    text = "Một câu hoàn chỉnh."
    assert _truncate(text, len(text)) == text


@pytest.mark.parametrize("mark", [".", "!", "?", "。", "\n\n"])
def test_last_sentence_or_paragraph_boundary_is_preferred(mark):
    first = "Mở đầu. Đoạn tiếp theo" + mark
    text = first + " Những từ còn lại của bài viết"
    assert _truncate(text, len(first) + 9) == first.rstrip() + " …"


def test_short_first_sentence_falls_back_to_last_whole_word():
    prefix = "Hi. Đây là một ví dụ"
    text = prefix + " dài hơn giới hạn"
    assert _truncate(text, len(prefix) + 2) == prefix + " …"


def test_no_punctuation_preserves_vietnamese_combining_marks_and_word_boundaries():
    prefix = "Nghiên cứu về"
    text = prefix + " tiếng Việt"
    assert _truncate(text, len(prefix) + 7) == prefix + " …"


def test_dots_inside_words_are_not_sentence_breaks():
    assert _truncate("Xem example.org/long-link ở đây", 20) == "Xem …"


@pytest.mark.parametrize("limit", [0, 1, 2, 200])
def test_no_usable_word_boundary_returns_no_excerpt(limit):
    assert _truncate("a" * 1000, limit) == ""


def test_large_pool_is_read_lazily_and_within_both_limits():
    config = QAConfig(max_context_chars=12000, max_context_items=8, chars_per_item=2000)
    access = Mock(spec=RepositoryAccessService)
    access.get_knowledge_item.side_effect = lambda key: article(int(key[3:]), "word " * 4000)
    selected = [ranked_item(i) for i in range(1, 101)]
    pack = ContextAssembler(access, config).assemble(selected, question="Q")
    assert access.get_knowledge_item.call_count == len(pack.blocks) == 6
    assert pack.dropped_items == 94
    assert all(0 < b.chars == len(b.text) <= config.chars_per_item for b in pack.blocks)
    assert sum(b.chars for b in pack.blocks) == pack.total_chars <= config.max_context_chars


def test_exactly_200_characters_remaining_can_still_be_used():
    config = QAConfig(max_context_chars=1000, chars_per_item=800)
    access = Mock(spec=RepositoryAccessService)
    access.get_knowledge_item.side_effect = [article(1, "a" * 800), article(2, "b" * 200)]
    rows = [ranked_item(i) for i in (1, 2, 3)]
    pack = ContextAssembler(access, config).assemble(rows, question="Q")
    assert pack.total_chars == 1000
    assert pack.dropped_items == 1
    assert access.get_knowledge_item.call_count == 2
