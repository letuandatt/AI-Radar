"""Select ranked knowledge items for context assembly."""

from app.config.qa import QAConfig
from app.services.qa.models import RankedCandidate


class ContextSelector:
    """Choose distinct items in the order supplied by the ranker."""

    def __init__(self, config: QAConfig) -> None:
        self._config = config

    def select(self, ranked: list[RankedCandidate]) -> list[RankedCandidate]:
        """Keep positive hits, falling back to the first item if none qualify."""
        seen: set[str] = set()
        selected: list[RankedCandidate] = []
        for row in ranked:
            knowledge_id = row.candidate.knowledge_id
            if knowledge_id in seen:
                continue
            seen.add(knowledge_id)
            if row.final_score > 0:
                selected.append(row)
                if len(selected) == self._config.max_context_items:
                    break
        return selected or ranked[:1]
