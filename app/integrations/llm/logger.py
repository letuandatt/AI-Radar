"""LLM Observability Logger."""

import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.core.logger import get_logger
from app.storage.knowledge.schema import (
    CREATE_LLM_LOGS_TABLE,
    IDX_LLM_LOGS_CREATED_AT_DDL,
    IDX_LLM_LOGS_PROVIDER_CREATED_DDL,
    migrate_llm_logs,
)

logger = get_logger(__name__)

SAFE_ERRORS = frozenset(
    {
        "ConnectionError",
        "TimeoutError",
        "TransientLLMError",
        "PermanentLLMError",
        "BudgetExceededError",
        "CircuitBreakerOpenError",
        "ValidationError",
        "ValueError",
        "SchemaError",
        "ProviderError",
    }
)


class LLMLogger:
    """
    Logs LLM calls to SQLite for observability.

    Args:
        db_path: Path to SQLite database.
        retention_days: Days to retain logs (default 30).
    """

    def __init__(self, db_path: Path, retention_days: int = 30) -> None:
        self.db_path = db_path
        self.retention_days = retention_days
        try:
            with closing(sqlite3.connect(db_path, timeout=0.2)) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(CREATE_LLM_LOGS_TABLE)
                conn.execute(IDX_LLM_LOGS_CREATED_AT_DDL)
                conn.execute(IDX_LLM_LOGS_PROVIDER_CREATED_DDL)
                migrate_llm_logs(conn)
        except sqlite3.Error:
            logger.warning("LLM usage storage initialization unavailable")

    def log(
        self,
        provider: str,
        model: str,
        prompt: str | None,
        response: str | None,
        tokens_in: int,
        tokens_out: int,
        latency_ms: float,
        cost_usd: float | None,
        status: str,
        error_type: str | None = None,
        error_message: str | None = None,
        prompt_name: str | None = None,
        prompt_version: str | None = None,
        request_type: str = "chat",
        tokens_estimated: bool = False,
        *,
        request_id: str | None = None,
        attempt_no: int = 1,
    ) -> bool:
        """Write only allowlisted telemetry. Legacy payload arguments are always discarded."""
        if (
            provider not in ("ollama", "groq")
            or request_type not in ("chat", "structured_chat")
            or status not in ("success", "error")
        ):
            return False
        code = None
        if status == "error":
            code = error_type if error_type in SAFE_ERRORS else "ProviderError"
        log_id = str(uuid.uuid4())
        try:
            with closing(sqlite3.connect(self.db_path, timeout=0.2)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO llm_logs (
                        log_id, request_id, attempt_no, request_type, provider, model,
                        tokens_in, tokens_out, tokens_estimated, latency_ms, cost_usd,
                        status, error_type, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        log_id,
                        request_id or log_id,
                        attempt_no,
                        request_type,
                        provider,
                        model,
                        tokens_in,
                        tokens_out,
                        int(tokens_estimated),
                        latency_ms,
                        cost_usd,
                        status,
                        code,
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
        except sqlite3.Error:
            logger.warning("LLM usage record unavailable")
            return False
        return True

    def cleanup_old_logs(self) -> int:
        """
        Delete logs older than retention_days.

        Returns:
            Number of deleted rows.
        """
        cutoff = (datetime.now(timezone.utc) - timedelta(days=self.retention_days)).isoformat()

        conn = sqlite3.connect(self.db_path)
        try:
            cursor = conn.execute(
                "DELETE FROM llm_logs WHERE created_at < ?",
                (cutoff,),
            )
            conn.commit()
            deleted = cursor.rowcount
            if deleted > 0:
                logger.info("LLMLogger: Cleaned up %d old logs", deleted)
            return deleted
        finally:
            conn.close()

    def get_stats(self, days: int = 7) -> dict:
        """
        Get aggregated stats for the last N days.

        Returns:
            Dict with total_calls, total_cost, avg_latency_ms, success_rate.
        """
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

        conn = sqlite3.connect(self.db_path)
        try:
            cursor = conn.execute(
                """
                SELECT COUNT(*)                                            as total_calls,
                       SUM(cost_usd)                                       as total_cost,
                       AVG(latency_ms)                                     as avg_latency_ms,
                       SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END) as success_count
                FROM llm_logs
                WHERE created_at >= ?
                """,
                (cutoff,),
            )
            row = cursor.fetchone()
            if row:
                total_calls, total_cost, avg_latency_ms, success_count = row
                success_rate = (success_count / total_calls * 100) if total_calls > 0 else 0.0
                return {
                    "total_calls": total_calls,
                    "total_cost": total_cost or 0.0,
                    "avg_latency_ms": avg_latency_ms or 0.0,
                    "success_rate": success_rate,
                }
            return {
                "total_calls": 0,
                "total_cost": 0.0,
                "avg_latency_ms": 0.0,
                "success_rate": 0.0,
            }
        finally:
            conn.close()
