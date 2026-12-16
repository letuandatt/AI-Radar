"""Select ranked knowledge items for context assembly."""

from app.config.qa import QAConfig
from app.services.qa.models import RankedCandidate


def _dedupe_by_id(ranked: list[RankedCandidate]) -> list[RankedCandidate]:
    """Keep the first occurrence of each knowledge ID in input order."""
    unique: dict[str, RankedCandidate] = {}
    for row in ranked:
        unique.setdefault(row.candidate.knowledge_id, row)
    return list(unique.values())


def _all_scores_zero(ranked: list[RankedCandidate]) -> bool:
    """Treat negative scores like zero for the single-item fallback."""
    return all(row.final_score <= 0.0 for row in ranked)


class ContextSelector:
    """Select in input order without sorting or renumbering the original ranks."""

    def __init__(self, config: QAConfig) -> None:
        self._config = config

    def select(self, ranked: list[RankedCandidate]) -> list[RankedCandidate]:
        """Keep positive hits, falling back to the first distinct hit if none qualify."""
        unique = _dedupe_by_id(ranked)
        if _all_scores_zero(unique):
            return unique[:1]
        return [row for row in unique if row.final_score > 0.0][: self._config.max_context_items]
