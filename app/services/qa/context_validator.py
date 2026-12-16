"""Check evidence structure before prompt construction without exposing source data."""

from urllib.parse import urlsplit

from app.config.qa import QAConfig
from app.services.qa.models import ContextPack, ContextValidationError


def _valid_url(value: str) -> bool:
    """Reject unsafe citation links before URL parsing can strip whitespace."""
    if not value or any(ord(char) < 33 for char in value):
        return False
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        return False


class ContextValidator:
    """Validate the pack in a fixed order and report only the failing category."""

    def __init__(self, config: QAConfig) -> None:
        self._config = config

    def validate(self, pack: ContextPack) -> None:
        """Accept empty packs and treat raw source markup as data."""
        blocks = pack.blocks
        if (
            len(blocks) > self._config.max_context_items
            or pack.total_chars != sum(block.chars for block in blocks)
            or pack.total_chars > self._config.max_context_chars
        ):
            raise ContextValidationError("Context invalid: budget")

        if any(block.label != f"K{i}" for i, block in enumerate(blocks, 1)):
            raise ContextValidationError("Context invalid: labels")

        ids = {block.knowledge_id for block in blocks}
        if len(ids) != len(blocks) or any(not key.strip() for key in ids):
            raise ContextValidationError("Context invalid: identity")

        if any(not block.text.strip() or block.chars != len(block.text) for block in blocks):
            raise ContextValidationError("Context invalid: content")

        if any(not _valid_url(block.source_url) for block in blocks):
            raise ContextValidationError("Context invalid: url")

        if any(
            not 0.0 <= block.relevance_score <= 1.0 or not 0.0 <= block.final_score <= 1.0
            for block in blocks
        ):
            raise ContextValidationError("Context invalid: score")
