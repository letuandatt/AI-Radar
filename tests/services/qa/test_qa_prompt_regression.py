"""Template contract for one or more validated context blocks."""

import re

import pytest

from app.config.qa import QAConfig
from app.prompts.loader import PromptLoader
from app.services.qa import ContextValidator
from app.services.qa.qa_prompt import QAPromptFactory
from tests.services.qa.test_context_validator import block, pack
from tests.services.qa.test_qa_prompt import analysis


def test_template_slots_and_output_fields():
    template = PromptLoader().load("qa/semantic_answer")
    assert re.findall(r"\{([^{}]+)\}", template) == ["question", "untrusted_data"]
    output = template.split("OUTPUT\n", 1)[1]
    assert re.findall(r'^- "(\w+)"', output, re.MULTILINE) == [
        "answer",
        "citation_ids",
        "confidence",
        "insufficient_context",
    ]
    assert "insufficient_context=true" in template
    assert "citation_ids=[]" in template


@pytest.mark.parametrize("count", [1, 8])
def test_factory_preserves_all_labels_and_links_at_both_limits(count):
    config = QAConfig()
    context = pack(
        *[
            block(i, title=f"Article {i}", source_url=f"https://example.org/article/{i}")
            for i in range(1, count + 1)
        ]
    )
    ContextValidator(config).validate(context)
    factory = QAPromptFactory(PromptLoader(), config)
    prompt = factory.build(analysis(), context)
    assert factory.build(analysis(), context) == prompt
    evidence = prompt.split("<untrusted_data>\n")[1].split("\n</untrusted_data>")[0]
    assert re.findall(r"^\[(K\d+)\] ", evidence, re.MULTILINE) == [
        row.label for row in context.blocks
    ]
    for row in context.blocks:
        assert prompt.count(row.source_url) == 1
        assert row.knowledge_id not in prompt
    assert not any(slot in prompt for slot in ("{question}", "{untrusted_data}", "{content_text}"))
