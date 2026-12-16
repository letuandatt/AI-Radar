"""Check evidence structure before prompt construction without exposing source data."""

from typing import Literal
from urllib.parse import urlsplit

from app.config.qa import QAConfig
from app.services.qa.models import ContextPack, ContextValidationError

ContextValidationCode = Literal["budget", "labels", "identity", "content", "url", "score"]


def _invalid(code: ContextValidationCode) -> ContextValidationError:
    return ContextValidationError(f"Context invalid: {code}")


def _valid_url(value: str) -> bool:
    """Reject unsafe citation links before URL parsing can strip whitespace."""
    if (
        not value
        or "\\" in value
        or any(char.isspace() or ord(char) < 33 or ord(char) == 127 for char in value)
    ):
        return False
    try:
        parsed = urlsplit(value)
        # urlsplit defers invalid and out-of-range port errors until attribute access.
        _ = parsed.port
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
            raise _invalid("budget")

        if any(block.label != f"K{i}" for i, block in enumerate(blocks, 1)):
            raise _invalid("labels")

        ids = {block.knowledge_id for block in blocks}
        if len(ids) != len(blocks) or any(not key.strip() for key in ids):
            raise _invalid("identity")

        if any(not block.text.strip() or block.chars != len(block.text) for block in blocks):
            raise _invalid("content")

        if any(not _valid_url(block.source_url) for block in blocks):
            raise _invalid("url")

        if any(
            not 0.0 <= block.relevance_score <= 1.0 or not 0.0 <= block.final_score <= 1.0
            for block in blocks
        ):
            raise _invalid("score")

    def validate_or_empty(self, pack: ContextPack) -> ContextPack:
        """Return the original pack, allowing an empty result for the executor."""
        if not pack.is_empty():
            self.validate(pack)
        return pack
