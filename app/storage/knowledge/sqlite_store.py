"""SQLite-based KnowledgeStore implementation.

Implements the KnowledgeStore protocol with SQLite persistence,
providing idempotent ingestion, retry logic, timeout handling,
and circuit breaker behavior.
"""

import json
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.core.circuit_breaker import CircuitBreaker, CircuitBreakerOpenError
from app.core.logger import get_logger
from app.core.retry import retry_on_transient_error
from app.models.feedback import FeedbackRating, adjusted_importance
from app.models.knowledge_object import KnowledgeObject
from app.models.metadata import ExtractionResult
from app.storage.knowledge.base import SQLiteConnectionManager
from app.storage.knowledge.indexes import MetadataIndexManager
from app.storage.knowledge.knowledge_store import SaveResult
from app.storage.knowledge.schema import (
    ALL_DDL_STATEMENTS,
    IDX_CONTENT_ANALYSES_IDENTITY_DDL,
    migrate_llm_logs,
)

logger = get_logger(__name__)


def _usage_utc(value: str) -> str | None:
    """Normalize ISO offsets without SQLite julianday's millisecond rounding."""
    try:
        when = datetime.fromisoformat(value)
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return when.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (TypeError, ValueError, OverflowError):
        return None


_SELECT_COLUMNS = """
    id,
    source_type,
    source_name,
    external_id,
    content_hash,
    source_url,
    title,
    content_text,
    metadata_json,
    fetched_at,
    published_at,
    created_at,
    updated_at,
    parser_version,
    normalizer_version,
    extractor_version,
    github_stars
"""


@dataclass(frozen=True)
class UpdateResult:
    """Result of a batch_update() operation.

    Attributes:
        updated: Number of objects successfully updated.
        skipped: Number of objects skipped (ID not found).
    """

    updated: int
    skipped: int

    @property
    def total_processed(self) -> int:
        """Total number of objects processed."""
        return self.updated + self.skipped


class SQLiteKnowledgeStore:
    """SQLite-backed KnowledgeStore with idempotent save semantics.

    Thread Safety:
        All database operations are serialized by an internal lock.
        This avoids SQLite API misuse when the store is shared across threads.
    """

    # ------------------------------------------------------------------
    # Initialization and Connection Lifecycle
    # ------------------------------------------------------------------

    def __init__(
        self,
        db_path: str | Path = "app/storage/knowledge/knowledge.db",
        timeout: float = 30.0,
        circuit_breaker: CircuitBreaker | None = None,
    ) -> None:
        self._conn_manager = SQLiteConnectionManager(db_path, timeout=timeout)
        self._circuit_breaker = circuit_breaker or CircuitBreaker()
        self._op_lock = threading.RLock()
        self._index_manager = MetadataIndexManager()
        self._init_schema()

    @property
    def conn_manager(self):
        """Return the ConnectionManager instance."""
        return self._conn_manager

    def llm_usage_summary(self, since: datetime) -> dict[str, Any]:
        """Aggregate one UTC window across providers without reading private content."""
        if since.utcoffset() is None:
            raise ValueError("Expected a timezone-aware start")
        start = since.astimezone(timezone.utc)
        with self._op_lock:
            conn = self._conn_manager.get_connection()
            end = datetime.now(timezone.utc)
            # Bound the index scan first. A local ISO date can differ from UTC by one day.
            conn.create_function("llm_utc", 1, _usage_utc, deterministic=True)
            row = conn.execute(
                """
                SELECT COUNT(DISTINCT COALESCE(NULLIF(request_id, ''), log_id)),
                       COUNT(*),
                       COUNT(*) FILTER (WHERE tokens_estimated = 1 OR cost_usd IS NULL),
                       COALESCE(SUM(tokens_in), 0), COALESCE(SUM(tokens_out), 0),
                       COALESCE(SUM(cost_usd), 0.0),
                       COUNT(*) FILTER (WHERE status = 'error'),
                       COUNT(*) FILTER (WHERE provider = 'ollama'),
                       COUNT(*) FILTER (WHERE provider = 'groq')
                  FROM llm_logs
                 WHERE provider IN ('ollama', 'groq')
                   AND created_at >= ? AND created_at < ?
                   AND llm_utc(created_at) BETWEEN ? AND ?
                """,
                (
                    (start.date() - timedelta(days=1)).isoformat(),
                    (end.date() + timedelta(days=2)).isoformat(),
                    start.isoformat(timespec="microseconds"),
                    end.isoformat(timespec="microseconds"),
                ),
            ).fetchone()
        counts = {"ollama": row[7], "groq": row[8]}
        return {
            "requests": row[0],
            "attempts": row[1],
            "estimated_attempts": row[2],
            "tokens_in": row[3],
            "tokens_out": row[4],
            "cost_usd": row[5],
            "errors": row[6],
            "by_provider": {name: n for name, n in counts.items() if n},
        }

    def llm_activity(self, days: int, end: datetime) -> list[dict[str, Any]]:
        """Equal rolling UTC intervals, oldest first. Never select prompts or responses."""
        if not 1 <= days <= 30 or end.utcoffset() is None:
            raise ValueError("Invalid activity window")
        end = end.astimezone(timezone.utc)
        start = end - timedelta(days=days)
        count = 24 if days == 1 else days
        width = (end - start) / count

        def bucket(value: str) -> int | None:
            stamp = _usage_utc(value)
            if not stamp:
                return None
            instant = datetime.fromisoformat(stamp)
            if not start <= instant <= end:
                return None
            return min((instant - start) // width, count - 1)

        with self._op_lock:
            conn = self._conn_manager.get_connection()
            conn.create_function("activity_bucket", 1, bucket, deterministic=True)
            try:
                rows = conn.execute(
                    """
                    SELECT activity_bucket(created_at), COUNT(*),
                           COALESCE(SUM(tokens_in),0) + COALESCE(SUM(tokens_out),0),
                           COALESCE(SUM(cost_usd),0), COUNT(*) FILTER (WHERE status='error')
                    FROM llm_logs WHERE provider IN ('ollama','groq')
                      AND created_at >= ? AND created_at < ?
                    GROUP BY 1
                    """,
                    (
                        (start.date() - timedelta(days=1)).isoformat(),
                        (end.date() + timedelta(days=2)).isoformat(),
                    ),
                ).fetchall()
            finally:
                conn.create_function("activity_bucket", 1, None)
        totals = {row[0]: row[1:] for row in rows}
        result = []
        for i in range(count):
            attempts, tokens, cost, errors = totals.get(i, (0, 0, 0, 0))
            result.append(
                dict(
                    start=start + i * width,
                    attempts=attempts,
                    tokens=tokens,
                    cost_usd=cost,
                    errors=errors,
                )
            )
        return result

    def close(self) -> None:
        """Close the underlying database connection."""
        with self._op_lock:
            self._conn_manager.close()

    # ------------------------------------------------------------------
    # Schema Initialization and Analysis Identity
    # ------------------------------------------------------------------

    def _init_schema(self) -> None:
        """Create tables and indexes if they do not exist."""
        with self._op_lock:
            conn = self._conn_manager.get_connection()
            try:
                conn.execute("BEGIN IMMEDIATE")
                for ddl in ALL_DDL_STATEMENTS:
                    conn.execute(ddl)
                migrate_llm_logs(conn)

                columns = {row[1] for row in conn.execute("PRAGMA table_info(knowledge_objects)")}
                if "github_stars" not in columns:
                    conn.execute(
                        "ALTER TABLE knowledge_objects ADD COLUMN github_stars INTEGER "
                        "CHECK (github_stars IS NULL OR github_stars >= 0)"
                    )
                self._ensure_analysis_identity(conn)

                # Ensure metadata indexes exist
                self._index_manager.ensure_indexes(conn)

                try:
                    conn.execute(
                        "ALTER TABLE knowledge_objects ADD COLUMN deleted_at TIMESTAMP DEFAULT NULL"
                    )
                except sqlite3.OperationalError:
                    pass  # Column already exists

                conn.commit()
                logger.info(
                    "SQLite schema initialized: %s",
                    self._conn_manager.db_path,
                )
            except sqlite3.Error as e:
                conn.rollback()
                logger.error("Failed to initialize schema: %s", e)
                raise

    @staticmethod
    def _ensure_analysis_identity(conn: sqlite3.Connection) -> None:
        """Keep the latest legacy analysis per item and enforce its identity.

        Runs inside the schema transaction. Timestamp ties are resolved by
        creation time, then rowid, so reopening the database is deterministic.
        """
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'index' "
            "AND name = 'uq_content_analyses_knowledge_id'"
        ).fetchone()
        if exists:
            return

        conn.execute(
            """
            DELETE
            FROM content_analyses
            WHERE rowid IN (SELECT rowid
                            FROM (SELECT rowid,
                                         ROW_NUMBER() OVER (
                        PARTITION BY knowledge_id
                        ORDER BY julianday(analyzed_at) DESC,
                                 julianday(created_at) DESC, rowid DESC
                    ) AS position
                                  FROM content_analyses)
                            WHERE position > 1)
            """
        )
        conn.execute(IDX_CONTENT_ANALYSES_IDENTITY_DDL)

    # ------------------------------------------------------------------
    # Circuit Breaker
    # ------------------------------------------------------------------

    def _check_circuit(self) -> None:
        """Raise if circuit breaker is open."""
        if not self._circuit_breaker.allow_request():
            raise CircuitBreakerOpenError(
                "SQLiteKnowledgeStore circuit breaker is open. "
                "Operations are temporarily suspended."
            )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def save_objects(
        self,
        objects: list[KnowledgeObject],
        *,
        guard: Callable[[sqlite3.Connection], None] | None = None,
        queue_indexes: bool = False,
    ) -> SaveResult:
        """Persist KnowledgeObjects with idempotent semantics.

        Rules:
        - Identity not found -> CREATE
        - Identity found + content_hash differs -> UPDATE
        - Identity found + content_hash same -> SKIP
        """
        self._check_circuit()

        try:
            result = self._save_objects_with_retry(objects, guard, queue_indexes=queue_indexes)
        except sqlite3.OperationalError:
            self._circuit_breaker.record_failure()
            raise

        self._circuit_breaker.record_success()
        return result

    def pending_index_updates(self) -> dict[str, int]:
        """Snapshot outstanding work without holding a transaction over network calls."""
        with self._op_lock:
            conn = self._conn_manager.get_connection()
            return dict(
                conn.execute(
                    "SELECT knowledge_id, ticket FROM pending_index_updates ORDER BY ticket"
                )
            )

    def acknowledge_index_updates(self, tickets: list[int]) -> None:
        """Never acknowledge a newer version queued while an older one was syncing."""
        with self._op_lock:
            conn = self._conn_manager.get_connection()
            with conn:
                conn.executemany(
                    "DELETE FROM pending_index_updates WHERE ticket = ?",
                    [(ticket,) for ticket in tickets],
                )

    def get_by_id(self, obj_id: str, include_deleted: bool = False) -> KnowledgeObject | None:
        """Retrieve a KnowledgeObject by internal ID.

        Args:
            obj_id: The internal UUID of the object.
            include_deleted: If True, also return soft-deleted objects.

        Returns:
            The matching KnowledgeObject, or None if not found.
        """
        self._check_circuit()

        with self._op_lock:
            conn = self._conn_manager.get_connection()

            if include_deleted:
                row = conn.execute(
                    f"""
                    SELECT {_SELECT_COLUMNS}
                    FROM knowledge_objects
                    WHERE id = ?
                    LIMIT 1
                    """,
                    (obj_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    f"""
                    SELECT {_SELECT_COLUMNS}
                    FROM knowledge_objects
                    WHERE id = ? AND deleted_at IS NULL
                    LIMIT 1
                    """,
                    (obj_id,),
                ).fetchone()

            if row is None:
                return None
            return self._row_to_knowledge_object(row)

    def get_by_external_id(self, external_id: str, source_type: str) -> KnowledgeObject | None:
        """Retrieve a KnowledgeObject by external identity.

        Only returns non-deleted objects.
        """
        self._check_circuit()

        with self._op_lock:
            conn = self._conn_manager.get_connection()
            row = conn.execute(
                f"""
                SELECT {_SELECT_COLUMNS}
                FROM knowledge_objects
                WHERE external_id = ? AND source_type = ? AND deleted_at IS NULL
                LIMIT 1
                """,
                (external_id, source_type),
            ).fetchone()

            if row is None:
                return None
            return self._row_to_knowledge_object(row)

    def get_by_content_hash(self, content_hash: str) -> KnowledgeObject | None:
        """Retrieve a KnowledgeObject by content hash.

        Only returns non-deleted objects.
        """
        self._check_circuit()

        with self._op_lock:
            conn = self._conn_manager.get_connection()
            row = conn.execute(
                f"""
                SELECT {_SELECT_COLUMNS}
                FROM knowledge_objects
                WHERE content_hash = ? AND deleted_at IS NULL
                LIMIT 1
                """,
                (content_hash,),
            ).fetchone()

            if row is None:
                return None
            return self._row_to_knowledge_object(row)

    def get_all(self) -> list[KnowledgeObject]:
        """Retrieve all non-deleted KnowledgeObjects."""
        self._check_circuit()

        with self._op_lock:
            conn = self._conn_manager.get_connection()
            rows = conn.execute(
                f"""
                SELECT {_SELECT_COLUMNS}
                FROM knowledge_objects
                WHERE deleted_at IS NULL
                """
            ).fetchall()

            return [self._row_to_knowledge_object(row) for row in rows]

    def has_live_items(self) -> bool:
        """Stop at the first visible record, without hydrating or counting the collection."""
        self._check_circuit()
        with self._op_lock:
            conn = self._conn_manager.get_connection()
            return (
                conn.execute(
                    "SELECT 1 FROM knowledge_objects WHERE deleted_at IS NULL LIMIT 1"
                ).fetchone()
                is not None
            )

    def count(self) -> int:
        """Return the total number of non-deleted KnowledgeObjects."""
        self._check_circuit()

        with self._op_lock:
            conn = self._conn_manager.get_connection()
            row = conn.execute(
                "SELECT COUNT(*) FROM knowledge_objects WHERE deleted_at IS NULL"
            ).fetchone()
            return int(row[0])

    # ------------------------------------------------------------------
    # Metadata Index Operations
    # ------------------------------------------------------------------

    def ensure_metadata_indexes(self) -> int:
        """Ensure all metadata indexes exist.

        Returns:
            Number of indexes created.
        """
        self._check_circuit()

        with self._op_lock:
            conn = self._conn_manager.get_connection()
            return self._index_manager.ensure_indexes(conn)

    def optimize_metadata_indexes(self) -> None:
        """Run ANALYZE to refresh SQLite query planner statistics."""
        self._check_circuit()

        with self._op_lock:
            conn = self._conn_manager.get_connection()
            self._index_manager.analyze(conn)

    def list_metadata_indexes(self) -> list[str]:
        """List existing metadata indexes on knowledge_objects table.

        Returns:
            Sorted list of index names.
        """
        self._check_circuit()

        with self._op_lock:
            conn = self._conn_manager.get_connection()
            return self._index_manager.list_existing_indexes(conn)

    # ------------------------------------------------------------------
    # Metadata Query Operations
    # ------------------------------------------------------------------

    def query_by_metadata(
        self,
        source_type: str | None = None,
        source_name: str | None = None,
        published_after: datetime | None = None,
        published_before: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
        include_deleted: bool = False,
    ) -> list[KnowledgeObject]:
        """Query KnowledgeObjects using indexed metadata filters.

        Args:
            source_type: Filter by source_type.
            source_name: Filter by source_name.
            published_after: Inclusive lower bound for published_at.
            published_before: Inclusive upper bound for published_at.
            limit: Maximum number of objects to return.
            offset: Pagination offset.
            include_deleted: If True, include soft-deleted objects.

        Returns:
            List of matching KnowledgeObjects, ordered by published_at DESC.
        """
        self._check_circuit()

        if limit <= 0:
            return []

        if offset < 0:
            raise ValueError("offset must be non-negative")

        clauses: list[str] = []
        params: list[Any] = []

        if not include_deleted:
            clauses.append("deleted_at IS NULL")

        if source_type is not None:
            clauses.append("source_type = ?")
            params.append(source_type)

        if source_name is not None:
            clauses.append("source_name = ?")
            params.append(source_name)

        if published_after is not None:
            clauses.append("published_at >= ?")
            params.append(self._to_iso(published_after))

        if published_before is not None:
            clauses.append("published_at <= ?")
            params.append(self._to_iso(published_before))

        where_clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        sql = f"""
            SELECT {_SELECT_COLUMNS}
            FROM knowledge_objects
            {where_clause}
            ORDER BY published_at DESC, created_at DESC
            LIMIT ? OFFSET ?
        """

        params.extend([limit, offset])

        with self._op_lock:
            conn = self._conn_manager.get_connection()
            rows = conn.execute(sql, params).fetchall()

            return [self._row_to_knowledge_object(row) for row in rows]

    def query_by_source(
        self,
        source_type: str,
        source_name: str | None = None,
        limit: int = 100,
        offset: int = 0,
        include_deleted: bool = False,
    ) -> list[KnowledgeObject]:
        """Query KnowledgeObjects by source.

        Args:
            source_type: Source type filter.
            source_name: Optional source name filter.
            limit: Maximum number of objects to return.
            offset: Pagination offset.
            include_deleted: If True, include soft-deleted objects.

        Returns:
            List of matching KnowledgeObjects.
        """
        return self.query_by_metadata(
            source_type=source_type,
            source_name=source_name,
            limit=limit,
            offset=offset,
            include_deleted=include_deleted,
        )

    def query_recent(
        self,
        limit: int = 100,
        source_type: str | None = None,
        source_name: str | None = None,
        include_deleted: bool = False,
    ) -> list[KnowledgeObject]:
        """Query recent KnowledgeObjects ordered by published_at DESC.

        Args:
            limit: Maximum number of objects to return.
            source_type: Optional source type filter.
            source_name: Optional source name filter.
            include_deleted: If True, include soft-deleted objects.

        Returns:
            List of recent KnowledgeObjects.
        """
        return self.query_by_metadata(
            source_type=source_type,
            source_name=source_name,
            limit=limit,
            offset=0,
            include_deleted=include_deleted,
        )

    # ------------------------------------------------------------------
    # Cursor-based Pagination
    # ------------------------------------------------------------------

    def query_by_cursor(
        self,
        cursor: str | None = None,
        limit: int = 50,
        source_type: str | None = None,
        source_name: str | None = None,
        include_deleted: bool = False,
    ) -> list[KnowledgeObject]:
        """Query KnowledgeObjects using cursor-based pagination.

        Cursor is the created_at timestamp (ISO string) of the last item
        from the previous page. Results are ordered by created_at DESC.

        Args:
            cursor: created_at ISO string of last item from previous page.
                    None for first page.
            limit: Maximum number of items to return.
            source_type: Optional source type filter.
            source_name: Optional source name filter.
            include_deleted: If True, include soft-deleted objects.

        Returns:
            List of KnowledgeObjects, ordered by created_at DESC.
        """
        self._check_circuit()

        if limit <= 0:
            return []

        clauses: list[str] = []
        params: list[Any] = []

        if not include_deleted:
            clauses.append("deleted_at IS NULL")

        if cursor is not None:
            clauses.append("created_at < ?")
            params.append(cursor)

        if source_type is not None:
            clauses.append("source_type = ?")
            params.append(source_type)

        if source_name is not None:
            clauses.append("source_name = ?")
            params.append(source_name)

        where_clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        sql = f"""
            SELECT {_SELECT_COLUMNS}
            FROM knowledge_objects
            {where_clause}
            ORDER BY created_at DESC
            LIMIT ?
        """
        params.append(limit)

        with self._op_lock:
            conn = self._conn_manager.get_connection()
            rows = conn.execute(sql, params).fetchall()

            return [self._row_to_knowledge_object(row) for row in rows]

    # ------------------------------------------------------------------
    # Statistics
    # ------------------------------------------------------------------

    def get_statistics(self) -> dict[str, Any]:
        """Get aggregate statistics about the knowledge repository.

        Returns:
            Dict with total_items, by_source, by_date_range.
        """
        self._check_circuit()

        with self._op_lock:
            conn = self._conn_manager.get_connection()

            # Total items
            total = conn.execute(
                "SELECT COUNT(*) FROM knowledge_objects WHERE deleted_at IS NULL"
            ).fetchone()[0]

            # By source
            source_rows = conn.execute(
                """
                SELECT source_type, source_name, COUNT(*) as cnt
                FROM knowledge_objects
                WHERE deleted_at IS NULL
                GROUP BY source_type, source_name
                ORDER BY cnt DESC
                """
            ).fetchall()

            by_source = {f"{row[0]}/{row[1]}": row[2] for row in source_rows}

            # By date range (last 30 days, grouped by day)
            date_rows = conn.execute(
                """
                SELECT DATE(published_at) as day, COUNT(*) as cnt
                FROM knowledge_objects
                WHERE deleted_at IS NULL
                  AND published_at IS NOT NULL
                  AND published_at >= DATE('now', '-30 days')
                GROUP BY DATE(published_at)
                ORDER BY day DESC
                """
            ).fetchall()

            by_date = {row[0]: row[1] for row in date_rows}

            # Last updated
            last_row = conn.execute(
                """
                SELECT MAX(updated_at)
                FROM knowledge_objects
                WHERE deleted_at IS NULL
                """
            ).fetchone()

            last_updated = last_row[0] if last_row and last_row[0] else None

            return {
                "total_items": total,
                "by_source": by_source,
                "by_date_range": by_date,
                "last_updated": last_updated,
            }

    def get_source_health(self) -> list[dict[str, Any]]:
        """Get health status per source.

        Returns:
            List of dicts with source info and item counts.
        """
        self._check_circuit()

        with self._op_lock:
            conn = self._conn_manager.get_connection()

            rows = conn.execute(
                """
                SELECT
                    source_type,
                    source_name,
                    COUNT(*) as total_items,
                    MAX(published_at) as last_published_at,
                    MAX(created_at) as last_created_at
                FROM knowledge_objects
                WHERE deleted_at IS NULL
                GROUP BY source_type, source_name
                ORDER BY source_type, source_name
                """
            ).fetchall()

            results = []
            for row in rows:
                results.append(
                    {
                        "source_type": row[0],
                        "source_name": row[1],
                        "total_items": row[2],
                        "last_published_at": row[3],
                        "last_created_at": row[4],
                    }
                )

            return results

    # ------------------------------------------------------------------
    # Delete Operations
    # ------------------------------------------------------------------

    def delete_by_id(self, obj_id: str, permanent: bool = False) -> bool:
        """Delete a KnowledgeObject by internal ID.

        Args:
            obj_id: The internal UUID of the object.
            permanent: If True, hard-delete (remove row).
                       If False (default), soft-delete (set deleted_at).

        Returns:
            True if deleted, False if not found.
        """
        self._check_circuit()

        with self._op_lock:
            conn = self._conn_manager.get_connection()

            if permanent:
                cursor = conn.execute(
                    "DELETE FROM knowledge_objects WHERE id = ?",
                    (obj_id,),
                )
            else:
                now = datetime.now(timezone.utc).isoformat()
                cursor = conn.execute(
                    """
                    UPDATE knowledge_objects
                    SET deleted_at = ?
                    WHERE id = ?
                      AND deleted_at IS NULL
                    """,
                    (now, obj_id),
                )

            conn.commit()
            deleted = cursor.rowcount > 0

            if deleted:
                mode = "hard" if permanent else "soft"
                logger.info("Deleted KnowledgeObject %s (%s)", obj_id, mode)
            else:
                logger.debug("delete_by_id: ID %s not found or already deleted", obj_id)

            return deleted

    def delete_by_source(self, source_type: str, source_name: str, permanent: bool = False) -> int:
        """Delete all KnowledgeObjects from a specific source.

        Args:
            source_type: The source type (e.g., "rss", "github").
            source_name: The source name (e.g., "techcrunch").
            permanent: If True, hard-delete. If False (default), soft-delete.

        Returns:
            Number of objects deleted.
        """
        self._check_circuit()

        with self._op_lock:
            conn = self._conn_manager.get_connection()

            if permanent:
                cursor = conn.execute(
                    """
                    DELETE
                    FROM knowledge_objects
                    WHERE source_type = ?
                      AND source_name = ?
                    """,
                    (source_type, source_name),
                )
            else:
                now = datetime.now(timezone.utc).isoformat()
                cursor = conn.execute(
                    """
                    UPDATE knowledge_objects
                    SET deleted_at = ?
                    WHERE source_type = ?
                      AND source_name = ?
                      AND deleted_at IS NULL
                    """,
                    (now, source_type, source_name),
                )

            conn.commit()
            deleted_count = cursor.rowcount

            mode = "hard" if permanent else "soft"
            logger.info(
                "Deleted %d KnowledgeObjects from source %s/%s (%s)",
                deleted_count,
                source_type,
                source_name,
                mode,
            )
            return deleted_count

    def delete_older_than(self, before: datetime, permanent: bool = True) -> int:
        """Delete KnowledgeObjects with created_at older than the given datetime.

        Args:
            before: Cutoff datetime. Objects with created_at < before are affected.
            permanent: If True (default), hard-delete.
                       If False, soft-delete.

        Returns:
            Number of objects deleted.
        """
        self._check_circuit()

        before_iso = before.isoformat()

        with self._op_lock:
            conn = self._conn_manager.get_connection()

            if permanent:
                cursor = conn.execute(
                    "DELETE FROM knowledge_objects WHERE created_at < ?",
                    (before_iso,),
                )
            else:
                now = datetime.now(timezone.utc).isoformat()
                cursor = conn.execute(
                    """
                    UPDATE knowledge_objects
                    SET deleted_at = ?
                    WHERE created_at < ?
                      AND deleted_at IS NULL
                    """,
                    (now, before_iso),
                )

            conn.commit()
            deleted_count = cursor.rowcount

            mode = "hard" if permanent else "soft"
            logger.info(
                "Deleted %d KnowledgeObjects older than %s (%s)",
                deleted_count,
                before_iso,
                mode,
            )
            return deleted_count

    def purge_expired_trash(self, before: datetime) -> int:
        """Hard-delete soft-deleted objects whose deleted_at is older than cutoff.

        This is used by retention policy to permanently remove objects
        that have been soft-deleted for more than N days.

        Args:
            before: Cutoff datetime. Objects with deleted_at < before are purged.

        Returns:
            Number of objects purged.
        """
        self._check_circuit()

        before_iso = before.isoformat()

        with self._op_lock:
            conn = self._conn_manager.get_connection()
            cursor = conn.execute(
                """
                DELETE
                FROM knowledge_objects
                WHERE deleted_at IS NOT NULL
                  AND deleted_at < ?
                """,
                (before_iso,),
            )
            conn.commit()

            purged_count = cursor.rowcount
            logger.info(
                "Purged %d expired soft-deleted KnowledgeObjects (deleted_at < %s)",
                purged_count,
                before_iso,
            )
            return purged_count

    # ------------------------------------------------------------------
    # Update Operations
    # ------------------------------------------------------------------

    def update_by_id(self, obj_id: str, updates: dict[str, Any]) -> bool:
        """Partial update: chỉ update fields được chỉ định.

        Allowed fields (whitelist):
            - title, content_text, source_url, published_at
            - metadata (ExtractionResult)
            - embedding_vector, vector_db_id

        Forbidden fields (identity + immutable):
            - id, source_type, source_name, external_id
            - created_at, fetched_at, content_hash
            - parser_version, normalizer_version, extractor_version

        Args:
            obj_id: Internal ID of the KnowledgeObject.
            updates: Dict of field names to new values.

        Returns:
            True if updated, False if not found.

        Raises:
            ValueError: If updates contain forbidden fields.
        """
        FORBIDDEN_FIELDS = {
            "id",
            "source_type",
            "source_name",
            "external_id",
            "created_at",
            "fetched_at",
            "parser_version",
            "normalizer_version",
            "extractor_version",
        }

        invalid = set(updates.keys()) & FORBIDDEN_FIELDS
        if invalid:
            raise ValueError(
                f"Cannot update forbidden fields: {invalid}. "
                f"Allowed fields: {set(updates.keys()) - FORBIDDEN_FIELDS}"
            )

        if not updates:
            return False

        self._check_circuit()

        with self._op_lock:
            conn = self._conn_manager.get_connection()

            # Check if exists
            existing = conn.execute(
                "SELECT id FROM knowledge_objects WHERE id = ? LIMIT 1",
                (obj_id,),
            ).fetchone()

            if existing is None:
                return False

            # Build UPDATE query dynamically
            set_clauses: list[str] = []
            values: list[Any] = []

            for field, value in updates.items():
                if field == "metadata" and value is not None:
                    # Serialize ExtractionResult to JSON
                    set_clauses.append("metadata_json = ?")
                    values.append(value.model_dump_json())
                elif field == "published_at":
                    set_clauses.append("published_at = ?")
                    values.append(self._to_iso(value))
                else:
                    set_clauses.append(f"{field} = ?")
                    values.append(value)

            # Always update updated_at
            now = datetime.now(timezone.utc).isoformat()
            set_clauses.append("updated_at = ?")
            values.append(now)

            values.append(obj_id)

            query = f"UPDATE knowledge_objects SET {', '.join(set_clauses)} WHERE id = ?"
            conn.execute(query, values)
            conn.commit()

            logger.debug(
                "Updated KnowledgeObject %s: fields=%s",
                obj_id,
                list(updates.keys()),
            )
            return True

    def update_metadata_by_id(self, obj_id: str, new_metadata: ExtractionResult) -> bool:
        """Update chỉ metadata JSON, giữ nguyên các field khác.

        Args:
            obj_id: Internal ID of the KnowledgeObject.
            new_metadata: New ExtractionResult to replace existing.

        Returns:
            True if updated, False if not found.
        """
        return self.update_by_id(obj_id, {"metadata": new_metadata})

    def update_content_by_id(self, obj_id: str, new_title: str, new_content: str) -> bool:
        """Update title + content_text + recalculate content_hash.

        Args:
            obj_id: Internal ID of the KnowledgeObject.
            new_title: New title.
            new_content: New content text.

        Returns:
            True if updated, False if not found.
        """
        from app.core.utils import compute_text_hash

        new_hash = compute_text_hash(new_content)
        return self.update_by_id(
            obj_id,
            {
                "title": new_title,
                "content_text": new_content,
                "content_hash": new_hash,
            },
        )

    def touch_by_id(self, obj_id: str) -> bool:
        """Chỉ update updated_at timestamp.

        Dùng cho heartbeat, cache invalidation, hoặc marking as recently accessed.

        Args:
            obj_id: Internal ID of the KnowledgeObject.

        Returns:
            True if touched, False if not found.
        """
        self._check_circuit()

        with self._op_lock:
            conn = self._conn_manager.get_connection()

            now = datetime.now(timezone.utc).isoformat()
            cursor = conn.execute(
                "UPDATE knowledge_objects SET updated_at = ? WHERE id = ?",
                (now, obj_id),
            )
            conn.commit()

            return cursor.rowcount > 0

    def batch_update(self, objects: list[KnowledgeObject]) -> "UpdateResult":
        """Explicit batch update (idempotent).

        Objects phải có ID hợp lệ (đã tồn tại trong DB).
        - Nếu ID không tồn tại → skip
        - Nếu ID tồn tại → update toàn bộ mutable fields

        Args:
            objects: List of KnowledgeObjects to update.

        Returns:
            UpdateResult with updated and skipped counts.
        """
        self._check_circuit()

        updated = 0
        skipped = 0

        with self._op_lock:
            conn = self._conn_manager.get_connection()

            with conn:
                for obj in objects:
                    existing = conn.execute(
                        "SELECT id FROM knowledge_objects WHERE id = ? LIMIT 1",
                        (obj.id,),
                    ).fetchone()

                    if existing is None:
                        skipped += 1
                        logger.debug("Skipped update for non-existent ID: %s", obj.id)
                        continue

                    self._update_object(conn, obj.id, obj)
                    updated += 1

        logger.info(
            "batch_update completed: %d updated, %d skipped",
            updated,
            skipped,
        )

        return UpdateResult(updated=updated, skipped=skipped)

    # ------------------------------------------------------------------
    # Refined Intelligence Documents
    # ------------------------------------------------------------------

    def save_intelligence_document(self, record: dict[str, Any]) -> None:
        """Persist a refined document under the shared operation lock."""
        from app.storage.knowledge.digest_records import save_document

        self._check_circuit()
        with self._op_lock, self._conn_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            save_document(conn, record)

    def get_intelligence_document(self, date: str) -> dict[str, Any] | None:
        """Read a persisted snapshot without running upstream services."""
        self._check_circuit()
        with self._op_lock:
            row = (
                self._conn_manager.get_connection()
                .execute(
                    "SELECT payload_json FROM intelligence_documents WHERE report_date=?", (date,)
                )
                .fetchone()
            )
            return json.loads(row[0]) if row else None

    # ------------------------------------------------------------------
    # Daily Digests
    # ------------------------------------------------------------------

    def load_digest_inputs(self, date: str, start: str, end: str) -> dict[str, Any]:
        """Read the publication cohort and intelligence in one SQLite snapshot."""
        from app.storage.knowledge.digest_records import load_inputs

        self._check_circuit()
        with self._op_lock, self._conn_manager.get_connection() as conn:
            conn.execute("BEGIN")
            return load_inputs(conn, date, start, end)

    def save_digest(self, record: dict[str, Any], **options: Any) -> dict[str, Any]:
        """Atomically persist or return the concurrent winner of a cached day."""
        from app.storage.knowledge.digest_records import save_digest

        self._check_circuit()
        with self._op_lock, self._conn_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            return save_digest(conn, record, **options)

    def get_digest(self, date: str) -> dict[str, Any] | None:
        """Read the archived payload, including its original intelligence snapshot."""
        self._check_circuit()
        with self._op_lock:
            row = (
                self._conn_manager.get_connection()
                .execute("SELECT payload_json FROM daily_digests WHERE digest_date=?", (date,))
                .fetchone()
            )
            return json.loads(row[0]) if row else None

    def get_digest_history(self, limit: int) -> list[str]:
        """Return persisted UTC report dates in descending order."""
        self._check_circuit()
        with self._op_lock:
            return [
                row[0]
                for row in self._conn_manager.get_connection()
                .execute(
                    "SELECT digest_date FROM daily_digests ORDER BY digest_date DESC LIMIT ?",
                    (limit,),
                )
                .fetchall()
            ]

    # ------------------------------------------------------------------
    # Daily Insight Reports
    # ------------------------------------------------------------------

    def load_intelligence_inputs(self, start: str, end: str) -> dict[str, Any]:
        """Read one UTC fetched cohort and patterns observed before the day ended.

        The SQL guard band is trimmed with exact datetime comparisons before
        limiting to 30 ranked candidates. Missing prerequisites fail explicitly.
        Reads share one SQLite transaction; no service models enter storage.
        """
        self._check_circuit()
        lower, upper = datetime.fromisoformat(start), datetime.fromisoformat(end)
        with self._op_lock, self._conn_manager.get_connection() as conn:
            conn.execute("BEGIN")
            rows = conn.execute(
                "SELECT k.id, k.fetched_at, s.final_score, a.knowledge_id "
                "FROM knowledge_objects k "
                "LEFT JOIN importance_scores s ON s.knowledge_id = k.id "
                "LEFT JOIN content_analyses a ON a.knowledge_id = k.id "
                "WHERE k.deleted_at IS NULL AND julianday(k.fetched_at) "
                "BETWEEN julianday(?) - 1.0/86400 AND julianday(?) + 1.0/86400 "
                "ORDER BY s.final_score DESC, k.id",
                (start, end),
            ).fetchall()
            selected: list[str] = []
            total = 0
            for identity, fetched, score, analysis_id in rows:
                instant = datetime.fromisoformat(fetched)
                if instant.utcoffset() is None:
                    instant = instant.replace(tzinfo=timezone.utc)
                if not lower <= instant < upper:
                    continue
                total += 1
                if score is None or analysis_id is None:
                    raise LookupError(f"Missing saved analysis or importance score: {identity}")
                if len(selected) < 30:
                    selected.append(identity)
            candidates = []
            for identity in selected:
                obj = self._row_to_knowledge_object(
                    conn.execute(
                        f"SELECT {_SELECT_COLUMNS} FROM knowledge_objects WHERE id = ?", (identity,)
                    ).fetchone()
                )
                cursor = conn.execute(
                    "SELECT knowledge_id, analyzed_at, themes_json, entities_json, sentiment, "
                    "key_claims_json, technical_depth, confidence FROM content_analyses "
                    "WHERE knowledge_id = ?",
                    (identity,),
                )
                analysis = dict(
                    zip([column[0] for column in cursor.description], cursor.fetchone())
                )
                for key in ("themes", "entities", "key_claims"):
                    analysis[key] = json.loads(analysis.pop(f"{key}_json"))
                score_row = conn.execute(
                    "SELECT payload_json FROM importance_scores WHERE knowledge_id = ?", (identity,)
                ).fetchone()
                candidates.append(
                    {"item": obj, "analysis": analysis, "score": json.loads(score_row[0])}
                )
            return {
                "total_items": total,
                "candidates": candidates,
                "patterns": self._patterns_as_of(conn, upper),
            }

    @staticmethod
    def _patterns_as_of(conn: sqlite3.Connection, end: datetime) -> list[dict[str, Any]]:
        """Select the latest observation per ID before the exclusive UTC day boundary."""
        # save_pattern_records writes UTC ISO timestamps and one snapshot per UTC
        # date. Seek by the daily key; julianday() rounds near-midnight instants.
        cutoff = end.astimezone(timezone.utc)
        rows = conn.execute(
            """
            WITH recent AS (
                SELECT s.pattern_id, s.observed_at, s.payload_json
                FROM discovered_patterns p
                JOIN pattern_snapshots s ON s.rowid = (
                    SELECT h.rowid FROM pattern_snapshots h
                    WHERE h.pattern_id = p.pattern_id AND h.observation_date <= ?
                      AND h.observed_at < ?
                    ORDER BY h.observation_date DESC LIMIT 1
                )
                ORDER BY s.observed_at DESC, s.pattern_id LIMIT 10
            )
            SELECT pattern_id, observed_at, payload_json FROM recent
            UNION ALL
            SELECT p.pattern_id, p.updated_at, p.payload_json
            FROM discovered_patterns p
            WHERE NOT EXISTS (
                SELECT 1 FROM pattern_snapshots h WHERE h.pattern_id = p.pattern_id
            )
            """,
            (cutoff.date().isoformat(), cutoff.isoformat()),
        )
        # Only legacy rows with no history may use updated_at: the writer sets
        # it to the observation time. first_detected cannot date a later payload.
        eligible = []
        for identity, stamp, payload in rows:
            try:
                observed = datetime.fromisoformat(stamp)
                if observed.utcoffset() is None:
                    raise ValueError("missing timezone")
            except (TypeError, ValueError):
                logger.warning("Skipping pattern_id=%s: unknown observation time", identity)
                continue
            if observed < end:
                eligible.append((observed, identity, payload))
        eligible.sort(key=lambda row: (-row[0].timestamp(), row[1]))
        return [
            dict(json.loads(payload), observed_at=observed.isoformat())
            for observed, _, payload in eligible[:10]
        ]

    def save_insights(self, records: list[dict[str, Any]], run: dict[str, Any]) -> None:
        """Atomically replace a report day, checking live citations and stale runs."""
        self._check_circuit()
        with self._op_lock, self._conn_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            old = conn.execute(
                "SELECT started_at FROM insight_runs WHERE report_date = ?", (run["report_date"],)
            ).fetchone()
            if old and datetime.fromisoformat(old[0]) > datetime.fromisoformat(run["started_at"]):
                raise ValueError("Cannot replace a newer insight run")
            for record in records:
                for citation in record["citations"]:
                    live = conn.execute(
                        "SELECT title, source_url, metadata_json FROM knowledge_objects "
                        "WHERE id = ? AND deleted_at IS NULL",
                        (citation["knowledge_id"],),
                    ).fetchone()
                    if live is None:
                        raise LookupError(f"Citation no longer exists: {citation['knowledge_id']}")
                    if (live[0], live[1], json.loads(live[2])["relevance_score"]) != (
                        citation["title"],
                        citation["source_url"],
                        citation["relevance_score"],
                    ):
                        raise ValueError("Citation source changed during generation; retry")
            conn.execute(
                "INSERT INTO insight_runs VALUES (?, ?, ?) ON CONFLICT(report_date) "
                "DO UPDATE SET started_at=excluded.started_at, payload_json=excluded.payload_json",
                (run["report_date"], run["started_at"], json.dumps(run, allow_nan=False)),
            )
            conn.execute("DELETE FROM insights WHERE report_date = ?", (run["report_date"],))
            conn.executemany(
                "INSERT INTO insights VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        row["insight_id"],
                        row["report_date"],
                        row["insight_type"],
                        row["title"],
                        row["description"],
                        json.dumps(row["evidence_ids"]),
                        json.dumps(row["citations"]),
                        row["confidence"],
                        row["generated_at"],
                        json.dumps(row, allow_nan=False),
                    )
                    for row in records
                ],
            )

    def read_insight_report(self, date: str | None = None) -> dict[str, Any]:
        """Read run and insights atomically; omitted date means latest successful day."""
        self._check_circuit()
        with self._op_lock, self._conn_manager.get_connection() as conn:
            conn.execute("BEGIN")
            if date is None:
                latest = conn.execute("SELECT MAX(report_date) FROM insight_runs").fetchone()[0]
                date = latest
            run = conn.execute(
                "SELECT payload_json FROM insight_runs WHERE report_date = ?", (date,)
            ).fetchone()
            rows = conn.execute(
                "SELECT payload_json FROM insights WHERE report_date = ? "
                "ORDER BY confidence DESC, insight_id",
                (date,),
            ).fetchall()
            return {
                "run": json.loads(run[0]) if run else None,
                "insights": [json.loads(row[0]) for row in rows],
            }

    # ------------------------------------------------------------------
    # Importance Scores
    # ------------------------------------------------------------------

    def load_importance_inputs(
        self, ids: list[str], start: str, end: str, week: str
    ) -> dict[str, Any]:
        """Read candidates, live analyses and a trend run in one SQLite snapshot.

        Chunk ID queries for SQLite parameter limits. The one-second SQL guard
        band is trimmed by exact aware datetime comparisons in the access layer.
        """
        self._check_circuit()
        with self._op_lock, self._conn_manager.get_connection() as conn:
            conn.execute("BEGIN")
            objects: list[KnowledgeObject] = []
            analyses: dict[str, dict[str, Any]] = {}
            analysis_sql = """
                SELECT a.knowledge_id, a.analyzed_at, a.themes_json, a.entities_json,
                       a.sentiment, a.key_claims_json, a.technical_depth, a.confidence,
                       k.source_type, k.source_name
                FROM content_analyses a JOIN knowledge_objects k ON k.id = a.knowledge_id
                WHERE k.deleted_at IS NULL AND
            """

            def collect(cursor: sqlite3.Cursor) -> None:
                names = [column[0] for column in cursor.description]
                for row in cursor.fetchall():
                    value = dict(zip(names, row))
                    analyses[value["knowledge_id"]] = value

            collect(
                conn.execute(
                    analysis_sql + " julianday(a.analyzed_at) BETWEEN julianday(?) - 1.0/86400 "
                    "AND julianday(?) + 1.0/86400",
                    (start, end),
                )
            )
            for offset in range(0, len(ids), 400):
                batch = ids[offset : offset + 400]
                placeholders = ",".join("?" for _ in batch)
                objects.extend(
                    self._row_to_knowledge_object(row)
                    for row in conn.execute(
                        f"SELECT {_SELECT_COLUMNS} FROM knowledge_objects "
                        f"WHERE deleted_at IS NULL AND id IN ({placeholders})",
                        batch,
                    ).fetchall()
                )
                collect(conn.execute(analysis_sql + f" a.knowledge_id IN ({placeholders})", batch))
            run = conn.execute(
                "SELECT payload_json FROM trend_runs WHERE week = ?", (week,)
            ).fetchone()
            trends = conn.execute(
                "SELECT payload_json FROM trend_snapshots WHERE week = ?", (week,)
            ).fetchall()
            return {
                "objects": objects,
                "analyses": list(analyses.values()),
                "trend_run": json.loads(run[0]) if run else None,
                "trends": [json.loads(row[0]) for row in trends],
            }

    @staticmethod
    def _personal_feedback(conn: sqlite3.Connection) -> bool:
        return bool(
            conn.execute("SELECT 1 FROM sqlite_master WHERE name='identity_state'").fetchone()
            and conn.execute(
                "SELECT 1 FROM identity_state WHERE activated_at IS NOT NULL"
            ).fetchone()
        )

    def save_importance_scores(self, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Save atomically using the latest feedback, even if it changed during scoring."""
        self._check_circuit()
        if not records:
            return []
        persisted = []
        with self._op_lock, self._conn_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            personal = self._personal_feedback(conn)
            for record in records:
                identity = record["knowledge_id"]
                if not conn.execute(
                    "SELECT 1 FROM knowledge_objects WHERE id = ? AND deleted_at IS NULL",
                    (identity,),
                ).fetchone():
                    raise LookupError(f"Knowledge item no longer exists: {identity}")
                old = conn.execute(
                    "SELECT computed_at FROM importance_scores WHERE knowledge_id = ?", (identity,)
                ).fetchone()
                if old and datetime.fromisoformat(old[0]) > datetime.fromisoformat(
                    record["computed_at"]
                ):
                    raise ValueError("Cannot overwrite a newer importance score")
                feedback = (
                    None
                    if personal
                    else conn.execute(
                        "SELECT rating FROM user_feedback WHERE knowledge_id = ?", (identity,)
                    ).fetchone()
                )
                record = self._apply_feedback(record, feedback[0] if feedback else None)
                conn.execute(
                    """
                    INSERT INTO importance_scores (knowledge_id, computed_at, final_score,
                        components_json, llm_adjusted, llm_score, payload_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(knowledge_id) DO UPDATE SET
                        computed_at=excluded.computed_at, final_score=excluded.final_score,
                        components_json=excluded.components_json,
                        llm_adjusted=excluded.llm_adjusted,
                        llm_score=excluded.llm_score, payload_json=excluded.payload_json
                    """,
                    (
                        identity,
                        record["computed_at"],
                        record["final_score"],
                        json.dumps(record["components"], allow_nan=False),
                        int(record["llm_adjusted"]),
                        record["llm_score"],
                        json.dumps(record, ensure_ascii=False, allow_nan=False),
                    ),
                )
                persisted.append(record)
        return persisted

    @staticmethod
    def _apply_feedback(record: dict[str, Any], rating: FeedbackRating | None) -> dict[str, Any]:
        """Always derive from the rule/LLM base; never adjust an already adjusted final score."""
        base = (
            0.7 * record["rule_score"] + 0.3 * record["llm_score"]
            if record["llm_score"] is not None
            else record["rule_score"]
        )
        return {
            **record,
            "score_version": "v2",
            "feedback_rating": rating,
            "final_score": adjusted_importance(base, rating),
        }

    def get_importance_score(self, knowledge_id: str) -> dict[str, Any] | None:
        """Return the latest saved score only while its knowledge item is live."""
        self._check_circuit()
        with self._op_lock:
            row = (
                self._conn_manager.get_connection()
                .execute(
                    "SELECT s.payload_json FROM importance_scores s JOIN knowledge_objects k "
                    "ON k.id = s.knowledge_id WHERE k.id = ? AND k.deleted_at IS NULL",
                    (knowledge_id,),
                )
                .fetchone()
            )
            return json.loads(row[0]) if row else None

    # ------------------------------------------------------------------
    # Reader Feedback
    # ------------------------------------------------------------------

    def save_user_feedback(
        self, knowledge_id: str, rating: FeedbackRating | None
    ) -> dict[str, Any]:
        """Replace or clear a choice and its score atomically; identical writes are no-ops."""
        self._check_circuit()
        adjusted_importance(0.5, rating)
        with self._op_lock, self._conn_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if self._personal_feedback(conn):
                raise RuntimeError("Account feedback required")
            current = self._read_user_feedback(conn, knowledge_id)
            if current["rating"] == rating:
                return current
            if rating is None:
                conn.execute("DELETE FROM user_feedback WHERE knowledge_id = ?", (knowledge_id,))
            else:
                conn.execute(
                    "INSERT INTO user_feedback (knowledge_id, rating, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(knowledge_id) DO UPDATE SET "
                    "rating=excluded.rating, updated_at=excluded.updated_at",
                    (knowledge_id, rating, datetime.now(timezone.utc).isoformat()),
                )
            if current["score"] is not None:
                score = self._apply_feedback(current["score"], rating)
                conn.execute(
                    "UPDATE importance_scores SET final_score = ?, payload_json = ? "
                    "WHERE knowledge_id = ?",
                    (score["final_score"], json.dumps(score, allow_nan=False), knowledge_id),
                )
            return self._read_user_feedback(conn, knowledge_id)

    @staticmethod
    def _read_user_feedback(conn: sqlite3.Connection, knowledge_id: str) -> dict[str, Any]:
        row = conn.execute(
            "SELECT k.id, f.rating, f.updated_at, s.payload_json FROM knowledge_objects k "
            "LEFT JOIN user_feedback f ON f.knowledge_id = k.id "
            "LEFT JOIN importance_scores s ON s.knowledge_id = k.id "
            "WHERE k.id = ? AND k.deleted_at IS NULL",
            (knowledge_id,),
        ).fetchone()
        if row is None:
            raise LookupError("Knowledge item not found")
        return {
            "knowledge_id": row[0],
            "rating": row[1],
            "updated_at": row[2],
            "score": json.loads(row[3]) if row[3] else None,
        }

    def get_user_feedback(self, knowledge_id: str) -> dict[str, Any]:
        """Read a choice and score in one statement; deleted items are unavailable."""
        self._check_circuit()
        with self._op_lock:
            return self._read_user_feedback(self._conn_manager.get_connection(), knowledge_id)

    def list_user_feedback_topics(self) -> list[dict[str, Any]]:
        """Read current topic metadata for live rated items only."""
        self._check_circuit()
        with self._op_lock:
            rows = (
                self._conn_manager.get_connection()
                .execute(
                    "SELECT f.rating, k.metadata_json FROM user_feedback f "
                    "JOIN knowledge_objects k ON k.id = f.knowledge_id WHERE k.deleted_at IS NULL"
                )
                .fetchall()
            )
            return [{"rating": row[0], "metadata_json": row[1]} for row in rows]

    # ------------------------------------------------------------------
    # Trend Runs and Snapshots
    # ------------------------------------------------------------------

    def query_trend_items(self, start: str, end: str) -> list[dict[str, Any]]:
        """Read live analyzed items in [start, end) by first persistence.

        A one-second SQL guard band avoids julianday rounding at microsecond
        boundaries; the final aware-datetime comparison is exact.
        """
        self._check_circuit()
        lower, upper = datetime.fromisoformat(start), datetime.fromisoformat(end)
        with self._op_lock:
            cursor = self._conn_manager.get_connection().execute(
                """
                SELECT a.knowledge_id, a.analyzed_at, a.created_at AS first_observed_at,
                       a.themes_json, a.entities_json, a.sentiment, a.key_claims_json,
                       a.technical_depth, a.confidence, k.source_type, k.source_name
                FROM content_analyses AS a
                JOIN knowledge_objects AS k ON k.id = a.knowledge_id
                WHERE k.deleted_at IS NULL
                  AND julianday(a.created_at) >= julianday(?) - 1.0 / 86400
                  AND julianday(a.created_at) < julianday(?) + 1.0 / 86400
                ORDER BY julianday(a.created_at), a.knowledge_id
                """,
                (start, end),
            )
            columns = [column[0] for column in cursor.description]
            rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
            return [
                row
                for row in rows
                if lower <= datetime.fromisoformat(row["first_observed_at"]) < upper
            ]

    def save_trend_snapshots(self, records: list[dict[str, Any]], run: dict[str, Any]) -> None:
        """Atomically replace a week's complete snapshot, including empty runs.

        BEGIN IMMEDIATE serializes stale-run checks across store instances.
        Any failure rolls back both run metadata and candidate replacement.
        """
        self._check_circuit()
        with self._op_lock, self._conn_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            old = conn.execute(
                "SELECT computed_at FROM trend_runs WHERE week = ?", (run["week"],)
            ).fetchone()
            if old and datetime.fromisoformat(old[0]) > datetime.fromisoformat(run["computed_at"]):
                raise ValueError("Cannot overwrite a newer trend run")
            conn.execute(
                "INSERT INTO trend_runs (week, computed_at, payload_json) VALUES (?, ?, ?) "
                "ON CONFLICT(week) DO UPDATE SET computed_at = excluded.computed_at, "
                "payload_json = excluded.payload_json",
                (run["week"], run["computed_at"], json.dumps(run, allow_nan=False)),
            )
            conn.execute("DELETE FROM trend_snapshots WHERE week = ?", (run["week"],))
            for record in records:
                conn.execute(
                    """
                    INSERT INTO trend_snapshots (
                        snapshot_id, week, trend_id, trend_type, trend_name,
                        current_count, baseline_count, delta_percent, trend_score,
                        computed_at, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record["snapshot_id"],
                        record["week"],
                        record["trend_id"],
                        record["type"],
                        record["name"],
                        record["current_count"],
                        record["baseline_count"],
                        record["delta_percent"],
                        record["trend_score"],
                        record["computed_at"],
                        json.dumps(record, ensure_ascii=False, allow_nan=False),
                    ),
                )

    def list_trend_snapshots(self, week: str) -> list[dict[str, Any]]:
        """Read unfiltered weekly candidates in deterministic score order."""
        self._check_circuit()
        with self._op_lock:
            rows = (
                self._conn_manager.get_connection()
                .execute(
                    "SELECT payload_json FROM trend_snapshots WHERE week = ? "
                    "ORDER BY trend_score DESC, trend_type, trend_name",
                    (week,),
                )
                .fetchall()
            )
            return [json.loads(row[0]) for row in rows]

    def get_trend_run(self, week: str) -> dict[str, Any] | None:
        """Distinguish a computed empty week from a week never computed."""
        self._check_circuit()
        with self._op_lock:
            row = (
                self._conn_manager.get_connection()
                .execute("SELECT payload_json FROM trend_runs WHERE week = ?", (week,))
                .fetchone()
            )
            return dict(json.loads(row[0])) if row else None

    # ------------------------------------------------------------------
    # Analyze Content
    # ------------------------------------------------------------------

    def query_analyses_in_window(self, start: str, end: str) -> list[dict[str, Any]]:
        """Read current analyses and source identities in an inclusive UTC window.

        Excludes soft-deleted knowledge items. Timestamp comparison uses
        julianday so equivalent instants with different offsets compare correctly.
        No pagination limit is applied to the analysis input.
        """
        self._check_circuit()
        with self._op_lock:
            conn = self._conn_manager.get_connection()
            cursor = conn.execute(
                """
                SELECT a.knowledge_id, a.analyzed_at, a.themes_json, a.entities_json,
                       a.sentiment, a.key_claims_json, a.technical_depth, a.confidence,
                       k.source_type, k.source_name
                FROM content_analyses AS a
                JOIN knowledge_objects AS k ON k.id = a.knowledge_id
                WHERE k.deleted_at IS NULL
                  AND julianday(a.analyzed_at) >= julianday(?)
                  AND julianday(a.analyzed_at) <= julianday(?)
                ORDER BY julianday(a.analyzed_at), a.knowledge_id
                """,
                (start, end),
            )
            columns = [column[0] for column in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]

    # ------------------------------------------------------------------
    # Pattern Discovery and History
    # ------------------------------------------------------------------

    def query_pattern_items(self, start: str, end: str) -> list[dict[str, Any]]:
        """Read live analyses by stable first-persisted time in (start, end]."""
        self._check_circuit()
        with self._op_lock:
            cursor = self._conn_manager.get_connection().execute(
                """
                SELECT a.knowledge_id, a.analyzed_at, a.created_at AS first_observed_at,
                       a.themes_json, a.entities_json, a.sentiment, a.key_claims_json,
                       a.technical_depth, a.confidence, k.source_type, k.source_name
                FROM content_analyses AS a
                JOIN knowledge_objects AS k ON k.id = a.knowledge_id
                WHERE k.deleted_at IS NULL
                  AND julianday(a.created_at) > julianday(?)
                  AND julianday(a.created_at) <= julianday(?)
                ORDER BY julianday(a.created_at), a.knowledge_id
                """,
                (start, end),
            )
            columns = [column[0] for column in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]

    def save_pattern_records(
        self, records: list[dict[str, Any]], observed_at: str
    ) -> list[dict[str, Any]]:
        """Save current records and daily history atomically, preserving first detection.

        Reject stale runs rather than allowing slow LLM responses to overwrite a
        newer result. Records are JSON data; no service models enter storage.
        """
        self._check_circuit()
        observed = datetime.fromisoformat(observed_at).astimezone(timezone.utc)
        saved = []
        with self._op_lock, self._conn_manager.get_connection() as conn:
            for record in records:
                item = dict(record)
                old = conn.execute(
                    "SELECT first_detected, updated_at FROM discovered_patterns "
                    "WHERE pattern_id = ?",
                    (item["pattern_id"],),
                ).fetchone()
                if old:
                    if datetime.fromisoformat(old[1]) > observed:
                        raise ValueError("Cannot overwrite a newer pattern observation")
                    item["first_detected"] = old[0]
                else:
                    item["first_detected"] = observed.isoformat()
                payload = json.dumps(item, ensure_ascii=False, allow_nan=False)
                conn.execute(
                    """
                    INSERT INTO discovered_patterns VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(pattern_id) DO UPDATE SET
                        updated_at = excluded.updated_at, payload_json = excluded.payload_json
                    """,
                    (
                        item["pattern_id"],
                        item["topic"],
                        item["pattern_type"],
                        item["time_window_days"],
                        item["first_detected"],
                        observed.isoformat(),
                        payload,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO pattern_snapshots VALUES (?, ?, ?, ?)
                    ON CONFLICT(pattern_id, observation_date) DO UPDATE SET
                        observed_at = excluded.observed_at, payload_json = excluded.payload_json
                    """,
                    (
                        item["pattern_id"],
                        observed.date().isoformat(),
                        observed.isoformat(),
                        payload,
                    ),
                )
                saved.append(item)
        return saved

    def query_pattern_history(self, pattern_id: str) -> list[dict[str, Any]]:
        """Return daily pattern payloads in chronological UTC order."""
        self._check_circuit()
        with self._op_lock:
            rows = (
                self._conn_manager.get_connection()
                .execute(
                    "SELECT payload_json, observed_at FROM pattern_snapshots "
                    "WHERE pattern_id = ? ORDER BY observation_date",
                    (pattern_id,),
                )
                .fetchall()
            )
            return [dict(json.loads(payload), observed_at=observed) for payload, observed in rows]

    # ------------------------------------------------------------------
    # Cross-Source Groups
    # ------------------------------------------------------------------

    def replace_cross_source_groups(
        self, time_window_days: int, rows: list[dict[str, Any]]
    ) -> None:
        """Atomically replace one window's current snapshot, including empty results.

        Concurrent writers are serialized; the last successful replacement wins.
        Other window lengths are independent. Storage accepts serialized records
        and does not import analysis service models.
        """
        self._check_circuit()
        with self._op_lock, self._conn_manager.get_connection() as conn:
            conn.execute(
                "DELETE FROM cross_source_groups WHERE time_window_days = ?",
                (time_window_days,),
            )
            conn.executemany(
                """
                INSERT INTO cross_source_groups (
                    group_id, time_window_days, topic, knowledge_ids_json,
                    source_count, sources_json, first_seen, last_seen, coverage_score
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        row["group_id"],
                        time_window_days,
                        row["topic"],
                        row["knowledge_ids_json"],
                        row["source_count"],
                        row["sources_json"],
                        row["first_seen"],
                        row["last_seen"],
                        row["coverage_score"],
                    )
                    for row in rows
                ],
            )

    # ------------------------------------------------------------------
    # Content Analysis
    # ------------------------------------------------------------------

    def query_unanalyzed(self, limit: int = 50) -> list[KnowledgeObject]:
        """Query KnowledgeObjects that do not have a content analysis yet.

        Args:
            limit: Maximum number of items to return.

        Returns:
            List of KnowledgeObjects without content analysis,
            ordered by created_at descending.
        """
        self._circuit_breaker.ensure_closed()

        with self._conn_manager.get_connection() as conn:
            cursor = conn.execute(
                """
                SELECT *
                FROM knowledge_objects
                WHERE id NOT IN (SELECT knowledge_id FROM content_analyses)
                  AND deleted_at IS NULL
                ORDER BY created_at DESC LIMIT ?
                """,
                (limit,),
            )
            rows = cursor.fetchall()

        return [self._row_to_knowledge_object(row) for row in rows]

    def save_analysis(
        self,
        analysis_id: str,
        knowledge_id: str,
        analyzed_at: str,
        themes_json: str,
        entities_json: str,
        sentiment: str,
        key_claims_json: str,
        technical_depth: str,
        confidence: float,
    ) -> None:
        """Upsert the latest analysis for a KnowledgeObject.

        Repeated saves preserve the existing analysis ID and creation time.
        Older results cannot overwrite a newer analysis.

        Args:
            analysis_id: Unique identifier for the analysis.
            knowledge_id: ID of the analyzed KnowledgeObject.
            analyzed_at: ISO timestamp of analysis.
            themes_json: JSON-serialized themes list.
            entities_json: JSON-serialized entities dict.
            sentiment: Sentiment value.
            key_claims_json: JSON-serialized key claims list.
            technical_depth: Technical depth value.
            confidence: Confidence score.
        """
        self._circuit_breaker.ensure_closed()

        with self._op_lock, self._conn_manager.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO content_analyses (analysis_id, knowledge_id, analyzed_at,
                                              themes_json, entities_json, sentiment,
                                              key_claims_json, technical_depth, confidence,
                                              created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(knowledge_id) DO
                UPDATE SET
                    analyzed_at = excluded.analyzed_at,
                    themes_json = excluded.themes_json,
                    entities_json = excluded.entities_json,
                    sentiment = excluded.sentiment,
                    key_claims_json = excluded.key_claims_json,
                    technical_depth = excluded.technical_depth,
                    confidence = excluded.confidence
                WHERE julianday(excluded.analyzed_at) >= julianday(content_analyses.analyzed_at)
                """,
                (
                    analysis_id,
                    knowledge_id,
                    analyzed_at,
                    themes_json,
                    entities_json,
                    sentiment,
                    key_claims_json,
                    technical_depth,
                    confidence,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

    # ------------------------------------------------------------------
    # Internal Atomic Saves
    # ------------------------------------------------------------------

    @retry_on_transient_error(
        exceptions=(sqlite3.OperationalError,),
    )
    def _save_objects_with_retry(
        self,
        objects: list[KnowledgeObject],
        guard: Callable[[sqlite3.Connection], None] | None = None,
        queue_indexes: bool = False,
    ) -> SaveResult:
        """Retry wrapper around the atomic save operation."""
        return self._save_objects_atomic(objects, guard, queue_indexes=queue_indexes)

    def _save_objects_atomic(
        self,
        objects: list[KnowledgeObject],
        guard: Callable[[sqlite3.Connection], None] | None = None,
        queue_indexes: bool = False,
    ) -> SaveResult:
        """Run save_objects as one serialized transaction."""
        created = 0
        updated = 0
        skipped = 0

        with self._op_lock:
            conn = self._conn_manager.get_connection()

            with conn:
                if guard:
                    conn.execute("BEGIN IMMEDIATE")
                    guard(conn)
                for obj in objects:
                    existing = self._find_existing_identity(
                        conn=conn,
                        source_type=obj.source_type,
                        source_name=obj.source_name,
                        external_id=obj.external_id,
                    )

                    if existing is None:
                        self._insert_object(conn, obj)
                        if queue_indexes:
                            self._queue_index_update(conn, obj.id)
                        created += 1
                        logger.debug(
                            "Created KnowledgeObject %s (external_id=%s)",
                            obj.id,
                            obj.external_id,
                        )
                        continue

                    existing_id, existing_hash, existing_stars = existing

                    if existing_hash != obj.content_hash:
                        self._update_object(conn, existing_id, obj)
                        updated += 1
                        logger.debug(
                            "Updated KnowledgeObject %s (external_id=%s)",
                            existing_id,
                            obj.external_id,
                        )
                    elif obj.github_stars is not None and obj.github_stars != existing_stars:
                        conn.execute(
                            "UPDATE knowledge_objects SET github_stars = ?, updated_at = ? "
                            "WHERE id = ?",
                            (obj.github_stars, datetime.now(timezone.utc).isoformat(), existing_id),
                        )
                        updated += 1
                    else:
                        skipped += 1
                        logger.debug(
                            "Skipped KnowledgeObject %s (content unchanged)",
                            obj.id,
                        )
                        continue
                    if queue_indexes:
                        self._queue_index_update(conn, existing_id)

        logger.info(
            "save_objects completed: %d created, %d updated, %d skipped",
            created,
            updated,
            skipped,
        )

        return SaveResult(created=created, updated=updated, skipped=skipped)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _queue_index_update(conn: sqlite3.Connection, knowledge_id: str) -> None:
        conn.execute(
            "INSERT OR REPLACE INTO pending_index_updates (knowledge_id) VALUES (?)",
            (knowledge_id,),
        )

    def _find_existing_identity(
        self,
        conn: sqlite3.Connection,
        source_type: str,
        source_name: str,
        external_id: str,
    ) -> tuple[str, str, int | None] | None:
        """Find existing record by identity triple.

        Returns:
            Tuple of (id, content_hash, github_stars), or None if not found.
        """
        row = conn.execute(
            """
            SELECT id, content_hash, github_stars
            FROM knowledge_objects
            WHERE source_type = ? AND source_name = ? AND external_id = ?
            LIMIT 1
            """,
            (source_type, source_name, external_id),
        ).fetchone()

        if row is None:
            return None

        return str(row[0]), str(row[1]), row[2]

    def _insert_object(self, conn: sqlite3.Connection, obj: KnowledgeObject) -> None:
        """Insert a new KnowledgeObject."""
        conn.execute(
            """
            INSERT INTO knowledge_objects (
                id,
                source_type,
                source_name,
                external_id,
                content_hash,
                source_url,
                title,
                content_text,
                metadata_json,
                fetched_at,
                published_at,
                created_at,
                updated_at,
                parser_version,
                normalizer_version,
                extractor_version,
                github_stars
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                obj.id,
                obj.source_type,
                obj.source_name,
                obj.external_id,
                obj.content_hash,
                obj.source_url,
                obj.title,
                obj.content_text,
                obj.metadata.model_dump_json(),
                self._to_iso(obj.fetched_at),
                self._to_iso(obj.published_at),
                self._to_iso(obj.created_at),
                self._to_iso(obj.updated_at),
                obj.parser_version,
                obj.normalizer_version,
                obj.extractor_version,
                obj.github_stars,
            ),
        )

    def _update_object(
        self,
        conn: sqlite3.Connection,
        existing_id: str,
        obj: KnowledgeObject,
    ) -> None:
        """Update an existing KnowledgeObject by internal id."""
        now = datetime.now(timezone.utc).isoformat()

        conn.execute(
            """
            UPDATE knowledge_objects
            SET
                content_hash = ?,
                source_url = ?,
                title = ?,
                content_text = ?,
                metadata_json = ?,
                published_at = ?,
                updated_at = ?,
                parser_version = ?,
                normalizer_version = ?,
                extractor_version = ?,
                github_stars = COALESCE(?, github_stars)
            WHERE id = ?
            """,
            (
                obj.content_hash,
                obj.source_url,
                obj.title,
                obj.content_text,
                obj.metadata.model_dump_json(),
                self._to_iso(obj.published_at),
                now,
                obj.parser_version,
                obj.normalizer_version,
                obj.extractor_version,
                obj.github_stars,
                existing_id,
            ),
        )

    # ------------------------------------------------------------------
    # Internal Row Conversion
    # ------------------------------------------------------------------

    def _row_to_knowledge_object(self, row: tuple[Any, ...]) -> KnowledgeObject:
        """Convert a SELECT row into a KnowledgeObject."""
        return KnowledgeObject(
            id=row[0],
            source_type=row[1],
            source_name=row[2],
            external_id=row[3],
            content_hash=row[4],
            source_url=row[5],
            title=row[6],
            content_text=row[7],
            metadata=ExtractionResult.model_validate_json(row[8]),
            fetched_at=self._parse_dt(row[9]) or datetime.now(timezone.utc),
            published_at=self._parse_dt(row[10]),
            created_at=self._parse_dt(row[11]) or datetime.now(timezone.utc),
            updated_at=self._parse_dt(row[12]) or datetime.now(timezone.utc),
            parser_version=row[13],
            normalizer_version=row[14],
            extractor_version=row[15],
            github_stars=row[16],
            embedding_vector=None,
            vector_db_id=None,
        )

    @staticmethod
    def _to_iso(value: datetime | None) -> str | None:
        """Convert datetime to ISO string or None."""
        if value is None:
            return None
        return value.isoformat()

    @staticmethod
    def _parse_dt(value: Any) -> datetime | None:
        """Parse ISO datetime string from SQLite."""
        if value is None or value == "":
            return None
        if isinstance(value, datetime):
            return value
        return datetime.fromisoformat(str(value))
