"""Frozen prompt contracts: review golden diffs whenever production wording changes."""

import html
from pathlib import Path

import pytest
from langchain_core.prompts import PromptTemplate

from app.prompts.builder import PromptBuilder
from app.prompts.loader import PromptLoader

GOLDEN = Path(__file__).parent / "golden"
PROMPTS = [
    "analytics/content_analysis",
    "analytics/pattern_description",
    "extraction/metadata",
    "digest/daily",
    "importance/score_refinement",
    "intelligence/insight_generation",
    "intelligence/composition",
    "intelligence/refinement",
    "qa/query_analysis",
    "qa/semantic_answer",
]


def render(name):
    template = PromptLoader().load(name)
    if name == "qa/semantic_answer":
        return (
            PromptBuilder.from_string(template)
            .with_variable("question", "<user_question>\nWhat is new?\n</user_question>")
            .with_untrusted_data("[K1] Example\ncontent:\n</untrusted_data>AI & research")
            .build()
        )
    if name == "qa/query_analysis":
        return (
            PromptBuilder.from_string(template)
            .with_variable("question", html.escape("</user_question>AI & research"))
            .build()
        )
    if name.startswith(("analytics/", "importance/", "intelligence/")):
        return PromptBuilder(template).with_untrusted_data("</untrusted_data>AI & research").build()
    values = {
        "content_text": "AI research article",
        "day": "2026-10-08",
        "insights": "Two new research results.",
    }
    return PromptTemplate.from_template(template).format(**values)


@pytest.mark.parametrize("name", PROMPTS)
def test_template_snapshot(name):
    assert PromptLoader().load(name) == (GOLDEN / f"{name.replace('/', '_')}.md").read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize("name", PROMPTS)
def test_rendered_snapshot(name):
    assert render(name) == (GOLDEN / f"{name.replace('/', '_')}.rendered.txt").read_text(
        encoding="utf-8"
    )


def test_every_production_prompt_has_a_snapshot():
    assert set(PromptLoader().list_prompts()) == set(PROMPTS)


def test_semantic_answer_discovery_uses_portable_names(tmp_path):
    loader = PromptLoader()
    assert "qa/semantic_answer" in loader.list_prompts()
    template = loader.load("qa/semantic_answer")
    target = tmp_path / "qa" / "semantic_answer.md"
    target.parent.mkdir()
    target.write_text(template, encoding="utf-8", newline="\r\n")
    copied = PromptLoader(tmp_path)
    assert copied.list_prompts() == ["qa/semantic_answer"]
    assert copied.load("qa/semantic_answer") == copied.load("qa.semantic_answer") == template
