"""Formatting preserves Markdown, declared citations and request-local metadata."""

import logging
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.config.qa import QAConfig
from app.services.qa.formatter import AnswerFormatter
from app.services.qa.models import AnswerDraft, AnswerValidationError, RAGResult
from tests.services.qa.test_context_validator import block, pack
from tests.services.qa.test_qa_prompt import analysis


def make_result(text="The release enables offline search on mobile [k1].", labels=("K1",)):
    return RAGResult(
        analysis=analysis("What changed?"),
        pack=pack(
            block(
                title="Release notes",
                source_url="https://example.org/news?part=1&sort=desc",
                source_name="News",
                published_at=datetime(2026, 12, 1, tzinfo=UTC),
                relevance_score=0.81234,
                final_score=0.2,
            ),
            block(2, title="Mobile search", relevance_score=0.61, final_score=0.98),
        ),
        prompt="Hidden prompt",
        draft=AnswerDraft(answer=text, citation_ids=list(labels), confidence=0.87654),
        retrieval_time_ms=15.236,
        context_time_ms=18.0,
        answer_time_ms=601.234,
    )


def test_output_uses_original_question_and_distinct_retrieval_and_answer_times():
    result = make_result()
    formatted = AnswerFormatter(QAConfig()).format(result)
    assert formatted.status == "answered"
    assert formatted.question == result.analysis.question
    assert formatted.context_items == 2
    assert formatted.confidence == result.draft.confidence
    assert formatted.retrieval_time_ms == 15.24
    assert formatted.answer_time_ms == 601.23
    assert formatted.answer == "The release enables offline search on mobile [K1]."
    assert len(formatted.citations) == 1
    assert result.draft.answer.endswith("[k1].")


def test_citations_follow_declared_order_and_use_relevance_instead_of_final_score():
    text = "The update works offline [K1] and on mobile [k2]."
    result = make_result(text, ("K2", "K1"))
    formatted = AnswerFormatter(QAConfig()).format(result)
    assert formatted.answer == text.replace("[k2]", "[K2]")
    assert [c.label for c in formatted.citations] == ["K2", "K1"]
    assert [c.knowledge_id for c in formatted.citations] == ["private-id-2", "private-id-1"]
    assert [c.relevance_score for c in formatted.citations] == [0.61, 0.81234]
    assert formatted.citations[0].published_at is None
    assert formatted.citations[1].source_url == result.pack.blocks[0].source_url


def test_markdown_and_tabs_survive_control_and_blank_line_cleanup(caplog):
    text = "  **Tin mới**\r\n\r\n  \r\n\r\n- A\tB\x00\x1f\x7f\x85 [k1]\r- <https://example.org>  "
    formatted = AnswerFormatter(QAConfig()).format(make_result(text))
    assert formatted.answer == "**Tin mới**\n\n- A\tB [K1]\n- <https://example.org>"
    assert not caplog.records


def test_html_removal_warns_without_disclosing_content(caplog):
    result = make_result(
        """<b title="a > b">Secret text</b><!-- hidden --><script>alert(1)</script> [k1]"""
    )
    with caplog.at_level(logging.WARNING):
        formatted = AnswerFormatter(QAConfig()).format(result)
    assert "Secret text" in formatted.answer and "[K1]" in formatted.answer
    assert "<" not in formatted.answer and ">" not in formatted.answer
    assert "hidden" not in formatted.answer and "alert(1)" not in formatted.answer
    (record,) = caplog.records
    assert record.levelno == logging.WARNING and "HTML" in record.getMessage()
    for value in ("Secret", "alert", "private-id", result.prompt, result.analysis.question):
        assert value not in repr(vars(record))


def test_removing_tags_and_controls_cannot_rebuild_raw_html():
    result = make_result("A report on local search <sp<b>an>text</sp\x00an> [k1]")
    assert AnswerFormatter(QAConfig()).format(result).answer == "A report on local search text [K1]"


@pytest.mark.parametrize("text", ["", "Not enough context."])
@pytest.mark.parametrize("empty", [False, True])
def test_insufficient_context_never_returns_citations(text, empty):
    result = make_result()
    result = replace(
        result,
        pack=pack() if empty else result.pack,
        draft=AnswerDraft(answer=text, confidence=0, insufficient_context=True),
    )
    formatted = AnswerFormatter(QAConfig()).format(result)
    assert formatted.status == "insufficient_context"
    assert formatted.answer == text
    assert formatted.citations == []
    assert formatted.context_items == (0 if empty else 2)


def test_legacy_timestamp_uses_the_same_utc_policy_as_ranking():
    stamp = datetime(2026, 12, 1)
    result = replace(make_result(), pack=pack(block(published_at=stamp)))
    citation = AnswerFormatter(QAConfig()).format(result).citations[0]
    assert citation.published_at == stamp.replace(tzinfo=UTC)


def test_unknown_source_is_not_silently_dropped():
    with pytest.raises(AnswerValidationError, match="^citation_unknown$"):
        AnswerFormatter(QAConfig()).format(make_result(labels=("K1", "K9")))


def test_invalid_source_url_is_rejected_even_when_called_without_context_validation():
    result = replace(make_result(), pack=pack(block(source_url="")))
    with pytest.raises(ValidationError):
        AnswerFormatter(QAConfig()).format(result)


def test_formatter_does_not_truncate_away_a_citation_to_meet_limits():
    with pytest.raises(AnswerValidationError, match="^answer_too_long$"):
        AnswerFormatter(QAConfig(max_answer_chars=100)).format(make_result("a" * 100 + "[K1]"))
