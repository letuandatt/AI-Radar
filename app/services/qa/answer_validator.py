"""Validate generated answers against the evidence available to this request."""

import re
from typing import Literal

from app.config.qa import QAConfig
from app.services.qa.models import AnswerDraft, AnswerValidationError, ContextPack

# Detect other citation-like labels as well, so [K1] cannot mask an invalid [X1].
_MARKER_RE = re.compile(r"\[([a-z]\d+)\]", re.IGNORECASE | re.ASCII)

AnswerValidationCode = Literal[
    "no_context",
    "answer_too_short",
    "answer_too_long",
    "citations_empty",
    "citation_unknown",
    "marker_unknown",
    "marker_missing",
]


def _invalid(code: AnswerValidationCode) -> AnswerValidationError:
    return AnswerValidationError(code)


class AnswerValidator:
    """Check citation labels and answer limits without rewriting model output."""

    def __init__(self, config: QAConfig) -> None:
        self._config = config

    def validate(self, draft: AnswerDraft, pack: ContextPack) -> None:
        """Accept a bounded refusal or an answer with at least one cited marker.

        Inline [k1] and [K1] match K1 without altering the answer. Structured
        citation IDs must use canonical labels. All labels must exist in the
        pack, but only one inline marker needs to match the citation list.
        """
        if pack.is_empty() and not draft.insufficient_context:
            raise _invalid("no_context")
        if len(draft.answer) > self._config.max_answer_chars:
            raise _invalid("answer_too_long")

        if draft.insufficient_context:
            if draft.citation_ids:
                raise _invalid("citations_empty")
            return

        if len(draft.answer.strip()) < self._config.min_answer_chars:
            raise _invalid("answer_too_short")
        if not draft.citation_ids:
            raise _invalid("citations_empty")

        labels = {block.label for block in pack.blocks}
        citations = set(draft.citation_ids)
        # Each label is available at most once in the structured citation list.
        if len(citations) != len(draft.citation_ids) or not citations <= labels:
            raise _invalid("citation_unknown")

        markers = {label.upper() for label in _MARKER_RE.findall(draft.answer)}
        if not markers <= labels:
            raise _invalid("marker_unknown")
        if markers.isdisjoint(citations):
            raise _invalid("marker_missing")

    def validate_or_raise(self, draft: AnswerDraft, pack: ContextPack) -> None:
        """Propagate validation failures to the executor before it returns a result."""
        self.validate(draft, pack)
