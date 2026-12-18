"""Build citable context from live knowledge records within a character budget."""

import logging
import re
from hashlib import sha256

from app.config.qa import QAConfig
from app.models.read_scope import ReadScope, public_link
from app.services.qa.models import (
    Candidate,
    ContextBlock,
    ContextPack,
    QANotFoundError,
    RankedCandidate,
)
from app.services.repository.access_service import RepositoryAccessService
from app.services.repository.query_models import KnowledgeDetailResponse

logger = logging.getLogger(__name__)
_MIN_REMAINING = 200
_ELLIPSIS = " …"
_SENTENCE_END = re.compile(r"[.!?](?=\s)|。|\n\n")


def _normalize(text: str) -> str:
    """Keep source wording and markup intact, normalizing only blank lines."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"\n(?:[ \t]*\n)+", "\n\n", normalized).strip()


def _truncate(text: str, limit: int) -> str:
    """Reserve space for the truncation marker and never split a word."""
    if len(text) <= limit:
        return text

    capacity = limit - len(_ELLIPSIS)
    if capacity <= 0:
        return ""

    # Look one character beyond the cut to distinguish punctuation in e.g. URLs.
    end = 0
    for match in _SENTENCE_END.finditer(text, 0, capacity + 1):
        if match.end() <= capacity:
            end = match.end()
    if end < 0.4 * limit:
        # A short introductory sentence should not discard most of the budget.
        end = capacity
        while end > 0 and not text[end].isspace():
            end -= 1
    excerpt = text[:end].rstrip()
    return excerpt + _ELLIPSIS if excerpt else ""


def _pinned_row(detail: KnowledgeDetailResponse) -> RankedCandidate:
    """Restore a user-selected item omitted by the ranking or selection limit."""
    candidate = Candidate(
        knowledge_id=detail.id,
        title=detail.title,
        source_url=detail.source_url,
        source_type=detail.source_type,
        source_name=detail.source_name,
        published_at=detail.published_at,
        snippet="",
        base_score=1.0,
        retrieval_method="context",
        content_hash=detail.content_hash,
    )
    return RankedCandidate(
        candidate, relevance_score=1.0, freshness_score=0.0, final_score=1.0, rank=1
    )


class ContextAssembler:
    """Fetch each selected article once, prioritizing the pinned chat item."""

    def __init__(self, access: RepositoryAccessService, config: QAConfig) -> None:
        self._access = access
        self._config = config

    def assemble(
        self,
        selected: list[RankedCandidate],
        *,
        question: str,
        pinned_knowledge_id: str | None = None,
        scope: ReadScope | None = None,
    ) -> ContextPack:
        """Assign consecutive citation labels only to usable excerpts."""
        rows = list(selected)
        prefetched = None
        if pinned_knowledge_id is not None:
            for i, row in enumerate(rows):
                if row.candidate.knowledge_id == pinned_knowledge_id:
                    rows.insert(0, rows.pop(i))
                    break
            else:
                prefetched = self._access.get_knowledge_item(pinned_knowledge_id)
                if prefetched is None:
                    raise QANotFoundError("Context knowledge item not found")
                rows.insert(0, _pinned_row(prefetched))

        remaining = self._config.max_context_chars
        blocks: list[ContextBlock] = []
        for row in rows:
            if len(blocks) >= self._config.max_context_items or remaining < _MIN_REMAINING:
                break
            candidate = row.candidate
            detail = prefetched or self._access.get_knowledge_item(candidate.knowledge_id)
            prefetched = None
            if detail is None or (
                scope is not None and not scope.allows(detail.source_type, detail.source_name)
            ):
                if candidate.knowledge_id == pinned_knowledge_id:
                    raise QANotFoundError("Context knowledge item not found")
                logger.debug("Skipping unavailable knowledge item %.8s", candidate.knowledge_id)
                continue

            source_url = detail.source_url
            if not source_url and candidate.knowledge_id != pinned_knowledge_id:
                source_url = candidate.source_url
            if scope is not None:
                source_url = public_link(detail.source_url or "")
            if not source_url or not source_url.strip():
                continue
            limit = min(self._config.chars_per_item, remaining)
            text = _truncate(_normalize(detail.content_text), limit)
            if not text:
                continue
            blocks.append(
                ContextBlock(
                    label=f"K{len(blocks) + 1}",
                    knowledge_id=detail.id,
                    title=detail.title,
                    source_url=source_url,
                    source_type=detail.source_type,
                    source_name=detail.source_name,
                    published_at=detail.published_at or candidate.published_at,
                    text=text,
                    chars=len(text),
                    relevance_score=row.relevance_score,
                    final_score=row.final_score,
                )
            )
            remaining -= len(text)

        material = "\x00".join(f"{block.knowledge_id}:{block.text}" for block in blocks)
        return ContextPack(
            question=question,
            blocks=tuple(blocks),
            total_chars=self._config.max_context_chars - remaining,
            context_hash=sha256(material.encode("utf-8")).hexdigest(),
            requested_items=len(selected),
            dropped_items=len(rows) - len(blocks),
        )
