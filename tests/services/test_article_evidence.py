"""Check both production prompts against short RSS items, independently of model phrasing."""

from html import unescape
from unittest.mock import MagicMock

import pytest

from app.models.article import RawArticle
from app.models.metadata import ExtractionResult
from app.prompts.loader import PromptLoader
from app.services.analysis.content_analyzer import ContentAnalyzer
from app.services.analysis.models import ContentAnalysisOutput
from app.services.extraction.content_sanitizer import ContentSanitizer
from app.services.extraction.metadata_extractor import MetadataExtractor
from app.services.normalization.field_mapper import FieldMapper
from app.services.normalization.standardizer import DataStandardizer
from app.services.repository.query_models import KnowledgeDetailResponse
from tests.fakes.llm import FakeLLMProvider


@pytest.mark.parametrize(
    ("title", "body"),
    [
        (
            "Sierra completes 3 months of work in 2 days with Codex",
            "Sierra uses Codex to build and scale an internal AI platform that helps employees "
            "find answers, prepare for meetings, ship code, and more.",
        ),
        (
            "Copilot Fusion: #1 among coding agents, at one-third the cost",
            "Copilot Fusion chooses the models, workflow, and reasoning effort for every turn "
            "of an agentic coding task. Here's how we built it, and how it ranked first on "
            "the Artificial Analysis Coding Agent Index.",
        ),
        (
            "A new search feature for teams",
            "The search feature lets team members find shared notes using natural language.",
        ),
    ],
)
async def test_both_stages_receive_headline_and_body_without_generated_claims(title, body):
    raw = RawArticle(title, "https://example.com/news", body, None, "News")
    (article,) = FieldMapper().map(DataStandardizer().standardize([raw]))
    # A generated summary must never become evidence for an independent claim.
    unsupported = "Cop: This beats competitors across organizations by 99%."
    metadata = ExtractionResult(summary=unsupported, topics=[], entities=[], relevance_score=0.8)
    analysis = ContentAnalysisOutput(
        themes=["technology"],
        sentiment="neutral",
        key_claims=[title],
        technical_depth="beginner",
        confidence=0.9,
    )
    provider = FakeLLMProvider(script=[metadata, analysis])
    result = await MetadataExtractor(provider, ContentSanitizer()).extract_single(article, 0, 1)
    access = MagicMock()
    access.get_knowledge_item.return_value = KnowledgeDetailResponse(
        id="news",
        title=article.title,
        source_type="rss",
        source_name=article.source_name,
        content_text=article.content,
        content_hash=article.raw_content_hash,
        metadata=result.model_dump(),
    )
    await ContentAnalyzer(access, provider, PromptLoader()).analyze("news")
    assert provider.schemas == [ExtractionResult, ContentAnalysisOutput]
    for _, prompt in provider.calls:
        source = prompt.rsplit("<untrusted_data>", 1)[1].split("</untrusted_data>", 1)[0]
        assert unescape(source).strip() == f"Title: {title}\nBody: {body}"
        assert unsupported not in prompt


@pytest.mark.parametrize(
    ("reference", "supported"),
    [
        ("compared to competitors", False),
        ("compared to the baseline", False),
        ("compared to competitors", True),
        ("compared to the baseline", True),
    ],
)
async def test_cost_reference_requires_source_support(reference, supported):
    title = "Copilot Fusion: #1 among coding agents, at one-third the cost"
    body = "Copilot Fusion ranked first on the Artificial Analysis Coding Agent Index."
    if supported:
        body += f" It runs at one-third the cost {reference}."
    (article,) = FieldMapper().map([RawArticle(title, "https://example.com", body, None, "News")])
    claim = f"Copilot Fusion runs at one-third the cost {reference}."
    metadata = ExtractionResult(
        summary=f"{claim} {body}", topics=[], entities=[], relevance_score=0.9
    )
    analysis = ContentAnalysisOutput(
        themes=["coding"],
        entities={},
        sentiment="positive",
        key_claims=[f"Cop: {body}", claim],
        technical_depth="intermediate",
        confidence=0.9,
    )
    provider = FakeLLMProvider(script=[metadata, analysis])
    summary = await MetadataExtractor(provider, ContentSanitizer()).extract_single(article, 0, 1)
    access = MagicMock()
    access.get_knowledge_item.return_value = KnowledgeDetailResponse(
        id="news",
        title=title,
        source_type="rss",
        source_name="News",
        content_text=body,
        content_hash=article.raw_content_hash,
    )
    result = await ContentAnalyzer(access, provider, PromptLoader()).analyze("news")
    access.save_content_analysis.assert_called_once_with(result)
    assert result.key_claims[0] == body
    for statement in (summary.summary, result.key_claims[1]):
        assert "one-third the cost" in statement
        assert (reference in statement) is supported
