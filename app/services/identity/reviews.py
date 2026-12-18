"""Local approval binds a saved digest to its exact live evidence."""

import hashlib
import sqlite3
import time
from dataclasses import dataclass

from app.models.read_scope import ReadScope, public_link, visibility
from app.services.digest.models import DailyDigest
from app.storage.knowledge.digest_records import check_document_sources, encode
from app.storage.knowledge.identity_store import IdentityStore


@dataclass(frozen=True)
class Preview:
    digest: DailyDigest
    fingerprint: str


def snapshot(db: sqlite3.Connection, day: str, scope: ReadScope) -> Preview:
    row = db.execute(
        "SELECT digest_id,payload_json FROM daily_digests WHERE digest_date=?", (day,)
    ).fetchone()
    if not row:
        raise ValueError("Missing digest")
    digest = DailyDigest.model_validate_json(row["payload_json"])
    if digest.digest_id != row["digest_id"] or digest.digest_date != day:
        raise ValueError("Inconsistent digest")
    document = digest.intelligence
    check_document_sources(db, document.model_dump(mode="json"))
    items = {i.knowledge_id: i for group in digest.sections for i in group.items}
    ids = set(items)
    # 0.7 trend and pattern aggregates do not pin the full input cohort.
    # Sample citations cannot prove that all contributing sources were public.
    for section in document.sections:
        if not section.blocks or section.trend_ids:
            raise ValueError("Incomplete evidence")
        refs = {c.knowledge_id for c in section.citations}
        for insight in section.insights:
            if insight.signal_ids or insight.insight_type in ("trend", "pattern"):
                raise ValueError("Untraceable aggregate")
            refs.update(c.knowledge_id for c in insight.citations)
            if not refs.issuperset(insight.evidence_ids):
                raise ValueError("Missing evidence")
        for block in section.blocks:
            if block.trend_ids or not refs.issuperset(block.evidence_ids):
                raise ValueError("Incomplete block")
        ids.update(refs)
    if not ids or document.metadata.total_trends:
        raise ValueError("Untraceable report")
    condition, params = visibility(scope)
    fingerprint = hashlib.sha256(row["payload_json"].encode())
    for key in sorted(ids):
        live = db.execute(
            f"SELECT * FROM knowledge_objects WHERE id=? AND deleted_at IS NULL AND {condition}",
            [key, *params],
        ).fetchone()
        if (
            not live
            or not live["source_url"]
            or public_link(live["source_url"]) != live["source_url"]
        ):
            raise ValueError("Restricted evidence")
        if key in items and any(
            getattr(items[key], k) != live[k]
            for k in ("source_url", "title", "source_name", "source_type")
        ):
            raise ValueError("Changed evidence")
        fingerprint.update(encode(dict(live)).encode())
    return Preview(digest, fingerprint.hexdigest())


def approve(store: IdentityStore, day: str, scope: ReadScope, admin: str, expected: str) -> None:
    with store.connection(write=True) as db:
        if not db.execute(
            "SELECT 1 FROM accounts WHERE id=? AND status='active' AND role='admin'", (admin,)
        ).fetchone():
            raise ValueError("Active admin required")
        current = snapshot(db, day, scope)
        if current.fingerprint != expected:
            raise ValueError("Review expired")
        db.execute("""CREATE TABLE IF NOT EXISTS digest_reviews(
            day TEXT PRIMARY KEY,digest_id TEXT NOT NULL,fingerprint TEXT NOT NULL,
            reviewer_id TEXT NOT NULL REFERENCES accounts(id), reviewed_at INTEGER NOT NULL)""")
        db.execute(
            "INSERT OR REPLACE INTO digest_reviews VALUES(?,?,?,?,?)",
            (day, current.digest.digest_id, expected, admin, int(time.time())),
        )


def reviewed(
    store: IdentityStore, scope: ReadScope, limit: int, day: str | None = None
) -> list[DailyDigest]:
    result = []
    with store.connection() as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='digest_reviews'"
        ).fetchone():
            return []
        for row in db.execute(
            "SELECT * FROM digest_reviews WHERE (? IS NULL OR day=?) ORDER BY day DESC", (day, day)
        ):
            try:
                current = snapshot(db, row["day"], scope)
            except (ValueError, TypeError, KeyError, OverflowError):
                continue
            if (
                current.fingerprint == row["fingerprint"]
                and row["digest_id"] == current.digest.digest_id
            ):
                result.append(current.digest)
                if len(result) == limit:
                    break
    return result
