"""Validate generated answers against the evidence available to this request."""

import re

from app.config.qa import QAConfig
from app.services.qa.models import AnswerDraft, AnswerValidationError, ContextPack

_MARKER_RE = re.compile(r"\[(K\d+)\]")


class AnswerValidator:
    """Check citation labels and answer limits without rewriting model output."""

    def __init__(self, config: QAConfig) -> None:
        self._config = config

    def validate(self, draft: AnswerDraft, pack: ContextPack) -> None:
        """Accept a bounded refusal or an answer with at least one cited marker."""
        if pack.is_empty() and not draft.insufficient_context:
            raise AnswerValidationError("no_context")
        if len(draft.answer) > self._config.max_answer_chars:
            raise AnswerValidationError("answer_too_long")

        if draft.insufficient_context:
            if draft.citation_ids:
                raise AnswerValidationError("citations_empty")
            return

        if len(draft.answer.strip()) < self._config.min_answer_chars:
            raise AnswerValidationError("answer_too_short")
        if not draft.citation_ids:
            raise AnswerValidationError("citations_empty")

        labels = {block.label for block in pack.blocks}
        citations = set(draft.citation_ids)
        # Each label is available at most once in the structured citation list.
        if len(citations) != len(draft.citation_ids) or not citations <= labels:
            raise AnswerValidationError("citation_unknown")

        markers = set(_MARKER_RE.findall(draft.answer))
        if not markers <= labels:
            raise AnswerValidationError("marker_unknown")
        if markers.isdisjoint(citations):
            raise AnswerValidationError("marker_missing")
