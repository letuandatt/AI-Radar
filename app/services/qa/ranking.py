"""Request-local scoring and source diversity for QA retrieval."""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from app.config.qa import QAConfig
from app.services.qa.models import Candidate, QueryAnalysis, RankedCandidate
from app.services.retrieval.fusion_retriever import freshness_boost


def _order(candidate: Candidate, score: float) -> tuple[bool, float, timedelta, str]:
    """Reserve the chat item before deduplication, source limits and truncation."""
    published = candidate.published_at
    if published is None:
        age = timedelta.max
    else:
        if published.tzinfo is None:
            published = published.replace(tzinfo=UTC)
        age = datetime.max.replace(tzinfo=UTC) - published
    return candidate.retrieval_method != "context", -score, age, candidate.knowledge_id


def _deduplicate(candidates: list[Candidate]) -> list[Candidate]:
    unique: dict[str | tuple[str, str], Candidate] = {}
    for candidate in candidates:
        key = candidate.content_hash or (
            re.sub(r"\W+", " ", candidate.title.casefold()).strip(),
            candidate.source_name,
        )
        previous = unique.get(key)
        if previous is None or _order(candidate, candidate.base_score) < _order(
            previous, previous.base_score
        ):
            unique[key] = candidate
    return list(unique.values())


class RankingService:
    """Rank candidates relative to the deduplicated pool for one request."""

    def __init__(self, config: QAConfig, *, clock: Callable[[], datetime] | None = None) -> None:
        self._config = config
        self._clock = clock or (lambda: datetime.now(UTC))

    def rank(
        self, candidates: list[Candidate], analysis: QueryAnalysis, *, top_k: int
    ) -> list[RankedCandidate]:
        """Use the same relevance and recency policy for every query intent."""
        if not candidates or top_k <= 0:
            return []
        now = self._clock()
        if now.utcoffset() is None:
            raise ValueError("Ranking clock must be timezone-aware")
        now = now.astimezone(UTC)
        config = self._config
        pool = _deduplicate(candidates)
        scores = [candidate.base_score for candidate in pool]
        low, high = min(scores), max(scores)
        scored = []
        for candidate in pool:
            relevance = 1.0 if high == low else (candidate.base_score - low) / (high - low)
            boost = freshness_boost(
                candidate.published_at,
                decay_days=config.freshness_decay_days,
                max_boost=config.freshness_max_boost,
                now=now,
            )
            freshness = boost / config.freshness_max_boost if config.freshness_max_boost else 0.0
            final = config.weight_relevance * relevance + config.weight_freshness * freshness
            scored.append(RankedCandidate(candidate, relevance, freshness, final, rank=0))

        counts: Counter[tuple[str, str]] = Counter()
        ranked: list[RankedCandidate] = []
        for row in sorted(scored, key=lambda row: _order(row.candidate, row.final_score)):
            source = row.candidate.source_type, row.candidate.source_name
            if counts[source] >= config.max_items_per_source:
                continue
            counts[source] += 1
            ranked.append(replace(row, rank=len(ranked) + 1))
            if len(ranked) == top_k:
                break
        return ranked
