"""Generate a bounded, atomic daily insight report from persisted evidence."""

import json
from collections.abc import Callable
from datetime import datetime, timezone
from time import perf_counter
from typing import TypedDict
from uuid import uuid4

from pydantic import GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema

from app.core.logger import get_logger
from app.integrations.llm.provider import LLMProvider
from app.integrations.ollama.ollama_client import OLLAMA_NUM_PREDICT
from app.prompts.builder import PromptBuilder
from app.prompts.loader import PromptLoader
from app.services.intelligence.context import (
    DailyInputs,
    displayed_trends,
    load_day,
    load_ranking,
    resolve_citation,
)
from app.services.intelligence.models import (
    Citation,
    Insight,
    InsightBatch,
    InsightRun,
    InsightType,
)
from app.services.repository.access_service import RepositoryAccessService
from app.services.trend.models import TrendRanking

logger = get_logger(__name__)


class _Signal(TypedDict):
    signal_id: str
    kind: str
    evidence_ids: list[str]
    facts: dict[str, object]


def _signals(day: DailyInputs, ranking: TrendRanking) -> list[_Signal]:
    signals: list[_Signal] = []
    for trend in displayed_trends(ranking)[:10]:
        signals.append(
            _Signal(
                signal_id=trend.trend_id,
                kind="trend",
                evidence_ids=trend.sample_knowledge_ids,
                facts={
                    "name": trend.name,
                    "week": ranking.week,
                    "baseline_week": ranking.run.baseline_week,
                    "comparison": trend.comparison,
                    "current_count": trend.current_count,
                    "baseline_count": trend.baseline_count,
                },
            )
        )
    for pattern in day.patterns:
        metrics = {
            k: pattern.metrics[k]
            for k in (
                "window_start",
                "window_end",
                "time_basis",
                "current_count",
                "previous_count",
                "emerging_baseline_count",
                "weekly_excluded_count",
                "current_source_count",
                "total_sources",
            )
            if k in pattern.metrics
        }
        signals.append(
            _Signal(
                signal_id=pattern.pattern_id,
                kind="pattern",
                evidence_ids=pattern.evidence_ids[:5],
                facts={
                    "type": pattern.pattern_type,
                    "topic": pattern.topic,
                    "window_days": pattern.time_window_days,
                    "observed_at": pattern.observed_at.isoformat(),
                    "metrics": metrics,
                },
            )
        )
    return signals


def _response_schema(evidence_ids: list[str], signals: list[_Signal]) -> type[InsightBatch]:
    """Constrain structured decoding to the exact identifiers in this request."""

    class SelectedInsightBatch(InsightBatch):
        @classmethod
        def __get_pydantic_json_schema__(
            cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
        ) -> JsonSchemaValue:
            schema = handler.resolve_ref_schema(
                super().__get_pydantic_json_schema__(core_schema, handler)
            )
            item = handler.resolve_ref_schema(schema["properties"]["insights"]["items"])
            fields = item["properties"]
            fields["evidence_ids"]["items"]["enum"] = evidence_ids
            if signals:
                fields["signal_ids"]["items"]["enum"] = [s["signal_id"] for s in signals]
            else:
                fields["signal_ids"]["maxItems"] = 0
            kinds = {"connection", "warning", *(s["kind"] for s in signals)}
            fields["insight_type"]["enum"] = sorted(kinds)
            return schema

    return SelectedInsightBatch


def _fit_prompt(
    template: str,
    context_tokens: int,
    header: dict[str, object],
    daily_ids: list[str],
    evidence: dict[str, dict[str, str]],
    signals: list[_Signal],
) -> tuple[str, set[str], list[_Signal], int, type[InsightBatch]]:
    """Drop whole low-priority records. Only retained references may be cited."""
    scaffold = PromptBuilder(template).with_untrusted_data("").build()
    # Fixed English instructions and schema: estimate at two bytes/token plus
    # chat framing headroom. Charge every variable UTF-8 byte after escaping.
    scaffold_bytes = len(scaffold.encode())
    signals = signals.copy()
    daily_ids = daily_ids.copy()
    while True:
        ids = dict.fromkeys(daily_ids)
        for signal in signals:
            ids.update(dict.fromkeys(signal["evidence_ids"]))
        data = {
            **header,
            "evidence": [evidence[key] for key in ids],
            "signals": [
                {
                    "signal_id": s["signal_id"],
                    "kind": s["kind"],
                    "evidence_ids": s["evidence_ids"],
                    **s["facts"],
                }
                for s in signals
            ],
        }
        prompt = (
            PromptBuilder(template)
            .with_untrusted_data(
                json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            )
            .build()
        )
        response_schema = _response_schema(list(ids), signals)
        schema_bytes = len(
            json.dumps(response_schema.model_json_schema(), ensure_ascii=False).encode()
        )
        fixed = (schema_bytes + scaffold_bytes + 1) // 2 + 192
        estimate = fixed + len(prompt.encode()) - scaffold_bytes
        if estimate + OLLAMA_NUM_PREDICT <= context_tokens:
            return prompt, set(ids), signals, estimate, response_schema
        if signals and (len(signals) > 1 or len(daily_ids) >= 2):
            signals.pop()
        elif len(daily_ids) > 2 or (signals and daily_ids):
            daily_ids.pop()
        else:
            raise ValueError("Minimum insight evidence exceeds the prompt budget")


class InsightGenerator:
    """Sync runner/API; async callers must offload the whole call with to_thread.

    At most one LLM call per day run, with 30 daily candidates, ten trend signals
    and ten saved patterns. Historical signal citations are separate from daily
    candidates. Failure preserves the prior report; a successful empty result
    replaces it. This validates provenance, not semantic truth of generated prose.
    """

    def __init__(
        self,
        access_service: RepositoryAccessService,
        llm_provider: LLMProvider,
        *,
        prompt_loader: PromptLoader | None = None,
        clock: Callable[[], datetime] | None = None,
        context_tokens: int = 4096,
    ) -> None:
        self._context_tokens = context_tokens
        self._access = access_service
        self._provider = llm_provider
        self._prompts = prompt_loader or PromptLoader()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def generate_insights(self, date: str) -> list[Insight]:
        """Load existing prerequisites, validate every draft, then replace one day."""
        started = self._clock()
        logger.info("Insight generation START: date=%s", date)
        start = perf_counter()
        day = load_day(self._access, date, started)
        ranking = load_ranking(self._access, date, started)
        candidates = _signals(day, ranking)
        signals = [s for s in candidates if len(set(s["evidence_ids"])) >= 2]
        daily_ids = [row.item.id for row in day.candidates]
        citations: dict[str, Citation] = {}
        evidence: dict[str, dict[str, str]] = {}
        for row in day.candidates:
            identity = row.item.id
            citations[identity] = resolve_citation(self._access, identity)
            evidence[identity] = {
                "knowledge_id": identity,
                "title": row.item.title[:300],
                "summary": row.item.metadata.summary[:480],
            }
        for signal in signals:
            for identity in signal["evidence_ids"]:
                if identity not in evidence:
                    citation = resolve_citation(self._access, identity)
                    item = self._access.get_knowledge_item(identity)
                    if item is None:
                        raise LookupError(f"Missing signal evidence: {identity}")
                    citations[identity] = citation
                    evidence[identity] = {
                        "knowledge_id": identity,
                        "title": citation.title[:300],
                        "summary": str(item.metadata.get("summary", ""))[:480],
                        "scope": "historical signal evidence",
                    }
        logger.info(
            "Insight inputs: sqlite_and_selection_s=%.3f daily=%d signals=%d unsupported=%d",
            perf_counter() - start,
            len(daily_ids),
            len(candidates),
            len(candidates) - len(signals),
        )
        drafts = InsightBatch(insights=[])
        sent_ids: set[str] = set()
        support: dict[str, tuple[str, set[str]]] = {}
        if len(evidence) >= 2:
            start = perf_counter()
            prompt, sent_ids, retained, estimate, response_schema = _fit_prompt(
                self._prompts.load("intelligence/insight_generation"),
                self._context_tokens,
                {
                    "report_date": date,
                    "daily_candidates": len(daily_ids),
                    "observed_daily_items": day.total_items,
                    "trend_status": ranking.status,
                },
                daily_ids,
                evidence,
                signals,
            )
            support = {s["signal_id"]: (s["kind"], set(s["evidence_ids"])) for s in retained}
            logger.info(
                "Insight prompt: build_s=%.3f evidence=%d signals=%d over_budget_signals=%d "
                "over_budget_evidence=%d estimated_input_tokens=%d context=%d output_reserve=%d",
                perf_counter() - start,
                len(sent_ids),
                len(retained),
                len(signals) - len(retained),
                len(evidence) - len(sent_ids),
                estimate,
                self._context_tokens,
                OLLAMA_NUM_PREDICT,
            )
            start = perf_counter()
            try:
                output = self._provider.structured_chat(prompt, response_schema)
            finally:
                logger.info("Insight provider: elapsed_s=%.3f", perf_counter() - start)
            drafts = InsightBatch.model_validate(output.model_dump())
        generated = self._clock()
        results = []
        for draft in drafts.insights:
            if not set(draft.evidence_ids) <= sent_ids:
                raise ValueError("LLM selected unknown evidence IDs")
            for signal_id in draft.signal_ids:
                if signal_id not in support:
                    raise ValueError("LLM selected an unknown signal ID")
                kind, signal_evidence = support[signal_id]
                if draft.insight_type in {"trend", "pattern"} and kind != draft.insight_type:
                    raise ValueError("Insight type does not match its persisted signal")
                if len(signal_evidence.intersection(draft.evidence_ids)) < 2:
                    raise ValueError("Each signal needs two of its own evidence IDs")
            results.append(
                Insight(
                    **draft.model_dump(),
                    insight_id=str(uuid4()),
                    report_date=date,
                    citations=[citations[key] for key in draft.evidence_ids],
                    generated_at=generated,
                )
            )
        run = InsightRun(
            report_date=date,
            started_at=started,
            generated_at=generated,
            candidate_count=len(day.candidates),
            insight_count=len(results),
            trend_week=ranking.week,
        )
        start = perf_counter()
        self._access.save_insights(results, run=run)
        logger.info("Insight storage: elapsed_s=%.3f", perf_counter() - start)
        logger.info("Insight generation DONE: date=%s, insights=%d", date, len(results))
        return results

    def get_insights_by_type(self, type: InsightType, limit: int = 5) -> list[Insight]:
        """Read the newest successful report day, including a successful empty day."""
        if type not in {"trend", "pattern", "connection", "warning"}:
            raise ValueError("Unknown insight type")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
            raise ValueError("limit must be between 1 and 10")
        _, rows = self._access.read_insight_report()
        return [row for row in rows if row.insight_type == type][:limit]
