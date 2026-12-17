"""Format a validated RAG turn as Markdown and separate citation metadata."""

import re
from datetime import UTC

from app.config.qa import QAConfig
from app.core.logger import get_logger
from app.services.qa.models import (
    AnswerCitation,
    AnswerValidationError,
    ContextBlock,
    QAAnswer,
    RAGResult,
)

logger = get_logger(__name__)

_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
# Respect quoted attribute values and leave Markdown autolinks such as <https://…> alone.
_HTML = re.compile(
    r"""<(script|style)\b[^>]*>.*?</\1\s*>|<!--.*?-->|"""
    r"""<!DOCTYPE\b[^>]*>|</?[a-z][\w.-]*(?=[\s/>])(?:[^>"']|"[^"]*"|'[^']*')*>""",
    re.IGNORECASE | re.DOTALL,
)
_MARKER = re.compile(r"\[k([0-9]+)\]")
_BLANK_LINES = re.compile(r"\n(?:[ \t]*\n){2,}")


def _markdown(text: str) -> str:
    text = _CONTROLS.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    cleaned = _HTML.sub("", text)
    if cleaned != text:
        logger.warning("Removed raw HTML from QA answer")
        # Removing adjacent tags can join fragments into a new tag.
        while _HTML.search(cleaned):
            cleaned = _HTML.sub("", cleaned)
    cleaned = _MARKER.sub(r"[K\1]", cleaned)
    return _BLANK_LINES.sub("\n\n", cleaned).strip()


def _citation(block: ContextBlock) -> AnswerCitation:
    published = block.published_at
    if published is not None and published.tzinfo is None:
        # Match RankingService's interpretation of legacy SQLite timestamps.
        published = published.replace(tzinfo=UTC)
    return AnswerCitation(
        label=block.label,
        knowledge_id=block.knowledge_id,
        title=block.title,
        source_url=block.source_url,
        source_type=block.source_type,
        source_name=block.source_name,
        published_at=published,
        relevance_score=block.relevance_score,
    )


class AnswerFormatter:
    """Expose only sources declared by the draft, in their original citation order."""

    def __init__(self, config: QAConfig) -> None:
        self._max_answer_chars = config.max_answer_chars

    def format(self, result: RAGResult) -> QAAnswer:
        """Convert one turn without modifying the input or appending a source list."""
        draft = result.draft
        if len(draft.answer) > self._max_answer_chars:
            raise AnswerValidationError("answer_too_long")
        citations = []
        if result.answered:
            blocks = {block.label: block for block in result.pack.blocks}
            for label in draft.citation_ids:
                if label not in blocks:
                    raise AnswerValidationError("citation_unknown")
                citations.append(_citation(blocks[label]))

        return QAAnswer(
            question=result.analysis.question,
            status="answered" if result.answered else "insufficient_context",
            answer=_markdown(draft.answer),
            citations=citations,
            confidence=draft.confidence,
            context_items=len(result.pack.blocks),
            retrieval_time_ms=round(result.retrieval_time_ms, 2),
            answer_time_ms=round(result.answer_time_ms, 2),
        )
