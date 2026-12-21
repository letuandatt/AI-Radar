"""Run-level observability: one JSON line per pipeline run (P1.9).

Each batch run (knowledge update, digest) records a single metrics line:
run_id, kind, timing, and the run's outcome fields (articles fetched/dedup/
kept/created/failed, llm calls/tokens/cost deltas, digest delivery status).
Metrics live in ``settings.run_metrics_path`` (JSONL — one append per run).
"""

import json
import math
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

from app.core.context import run_scope
from app.core.logger import get_logger
from app.core.metrics import KINDS, active

logger = get_logger(__name__)


NUMERIC_FIELDS = frozenset(
    """
articles_fetched articles_after_dedup articles_selected objects_created objects_updated
objects_indexed index_sync_failed
objects_failed objects_skipped objects_filtered sources_total sources_ok sources_failed
llm_calls llm_tokens llm_cost_usd group_days pattern_days accepted skipped failed unknown
not_configured content_analyzed groups_created patterns_created digest_sent
""".split()
)
CODES = {
    "status": {"running", "success", "failed", "partial"},
    "stage": {"input", "bootstrap", "acquisition", "processing", "analysis", "report", "complete"},
    "input_mode": {"file", "live"},
    "digest_status": {"not_ready", "empty", "incomplete", "complete", "unavailable"},
}


def safe_metrics(values: dict[str, Any]) -> dict[str, Any]:
    result = {}
    for k, v in values.items():
        if (
            k in NUMERIC_FIELDS
            and type(v) in (int, float, bool)
            and 0 <= v <= 1e15
            and math.isfinite(v)
        ):
            result[k] = v
        elif k in CODES and type(v) is str and v in CODES[k]:
            result[k] = v
    return result


@dataclass
class RunMetrics:
    """Metrics for ONE run. Create with :meth:`start`, finish with :meth:`finish`."""

    run_id: str
    kind: str
    started_at: str
    started_perf: float = field(default_factory=time.perf_counter, repr=False)
    finished_at: str | None = None
    duration_seconds: float = 0.0
    metrics: dict[str, Any] = field(default_factory=dict)

    @staticmethod
    def start(kind: str) -> "RunMetrics":
        """Begin a run of ``kind`` (e.g. "knowledge_update", "digest")."""
        return RunMetrics(
            run_id=uuid.uuid4().hex,
            kind=kind,
            started_at=datetime.now(timezone.utc).isoformat(),
        )

    def context(self):
        return run_scope(self.run_id)

    def set(self, **values: Any) -> None:
        """Attach outcome fields to the run."""
        self.metrics.update(values)

    _finish_lock: Lock = field(default_factory=Lock, init=False, repr=False, compare=False)

    def finish(self) -> None:
        with self._finish_lock:
            if self.finished_at is not None:
                return
            self._finish()
            logger.info(
                "run", extra={"event": "run_complete", "duration_ms": self.duration_seconds * 1000}
            )
            status = self.metrics.get("status")
            if not status:
                status = {
                    "not_ready": "failed",
                    "unavailable": "failed",
                    "incomplete": "partial",
                    "complete": "success",
                    "empty": "success",
                }.get(self.metrics.get("digest_status", ""), "unknown")
            active.get().increment("pipeline_runs_total", dict(kind=self.kind, status=status))
            active.get().observe(
                "pipeline_duration_seconds", self.duration_seconds, dict(kind=self.kind)
            )

    def _finish(self) -> None:
        """Stamp the end time and duration."""
        self.finished_at = datetime.now(timezone.utc).isoformat()
        self.duration_seconds = round(time.perf_counter() - self.started_perf, 3)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "kind": self.kind if self.kind in KINDS else "other",
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_seconds": self.duration_seconds,
            "metrics": safe_metrics(self.metrics),
        }

    def save_jsonl(self, path: Path) -> Path:
        """Append this run as one JSON line (creates the file if missing)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(self.to_dict(), ensure_ascii=False) + "\n")
        logger.info("saved", extra={"event": "run_saved"})
        return path
