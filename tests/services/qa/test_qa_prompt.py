"""Answer prompts built from the original question and ordered evidence."""

import logging
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from app.config.qa import QAConfig
from app.prompts.builder import PromptBuildError
from app.prompts.loader import PromptLoader, PromptNotFoundError
from app.services.qa.models import QARequestError, QueryAnalysis
from app.services.qa.qa_prompt import QAPromptFactory
from tests.services.qa.test_context_validator import block, pack

NOW = datetime(2026, 12, 17, tzinfo=UTC)


def analysis(question="What's new?"):
    return QueryAnalysis(question=question, normalized_query="search-only", analyzed_at=NOW)


def test_prompt_uses_original_question_and_ordered_blocks_without_internal_ids():
    rows = [
        block(1, title="First", source_url="https://example.org/first", published_at=NOW),
        block(2, title="Second", source_url="https://example.org/second"),
    ]
    prompt = QAPromptFactory(PromptLoader(), QAConfig()).build(analysis(), pack(*rows))
    assert "<user_question>\nWhat&#x27;s new?\n</user_question>" in prompt
    assert "search-only" not in prompt
    assert "Private question" not in prompt
    evidence = prompt.split("<untrusted_data>\n")[1].split("\n</untrusted_data>")[0]
    assert evidence == (
        "[K1] First\nsource_type: rss | source_name: news\nurl: https://example.org/first\n"
        "published_at: 2026-12-17T00:00:00+00:00\ncontent:\nPrivate evidence.\n\n"
        "[K2] Second\nsource_type: rss | source_name: news\nurl: https://example.org/second\n"
        "published_at: unknown\ncontent:\nPrivate evidence."
    )
    for row in rows:
        assert prompt.count(row.source_url) == 1
        assert row.knowledge_id not in prompt


def test_question_metadata_and_content_are_escaped_once(caplog):
    context = pack(block(title="AI & ML", source_name="<publisher>", text="<untrusted_data>"))
    with caplog.at_level(logging.DEBUG):
        prompt = QAPromptFactory(PromptLoader(), QAConfig()).build(
            analysis("<script>private</script>"), context
        )
    assert "&lt;script&gt;private&lt;/script&gt;" in prompt
    assert "AI &amp; ML" in prompt
    assert "&lt;publisher&gt;" in prompt
    assert "&lt;untrusted_data&gt;" in prompt
    assert "&amp;lt;" not in prompt
    assert prompt.count("<untrusted_data>") == prompt.count("</untrusted_data>") == 1
    assert f"estimated_tokens={len(prompt) // 4}" in caplog.text
    for sensitive in ("private", "publisher", "AI &", "example.org", "untrusted_data"):
        assert sensitive not in caplog.text


def test_empty_pack_is_rejected():
    factory = QAPromptFactory(PromptLoader(), QAConfig())
    with pytest.raises(QARequestError, match="^No context to build prompt$"):
        factory.build(analysis(), pack())


def test_missing_template_fails_at_initialization(tmp_path):
    with pytest.raises(PromptNotFoundError):
        QAPromptFactory(PromptLoader(tmp_path), QAConfig())


@pytest.mark.parametrize(
    "template",
    [
        "{question}",
        "{untrusted_data}",
        "{question}{untrusted_data}{untrusted_data}",
        "{question}{untrusted_data}{content_text}",
        "{question}{untrusted_data}{unknown}",
    ],
)
def test_missing_duplicate_or_unknown_slots_fail_at_build(template):
    loader = Mock(spec=PromptLoader)
    loader.load.return_value = template
    factory = QAPromptFactory(loader, QAConfig())
    loader.load.assert_called_once_with("qa/semantic_answer")
    with pytest.raises(PromptBuildError):
        factory.build(analysis(), pack(block()))


def test_factory_loads_once_and_keeps_requests_isolated():
    loader = Mock(wraps=PromptLoader())
    factory = QAPromptFactory(loader, QAConfig())
    first = factory.build(analysis("Question A"), pack(block(text="Article A")))
    second = factory.build(analysis("Question B"), pack(block(text="Article B")))
    assert "Article A" in first and "Article B" in second
    assert "Article A" not in second and "Question A" not in second
    loader.load.assert_called_once_with("qa/semantic_answer")
