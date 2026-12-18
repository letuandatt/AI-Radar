"""Offline cutover, with a verified pre-migration backup and one write transaction."""

import os
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app.services.importance.models import ImportanceScore
from app.storage.knowledge.identity_store import IdentityStore
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore


@dataclass
class Report:
    owner_id: str
    rows: int = 0
    missing: int = 0
    invalid: int = 0
    scores: int = 0
    activated: bool = False


def backup_and_check(store: IdentityStore, destination: Path) -> None:
    """A second connection sees the frozen committed snapshot under BEGIN IMMEDIATE."""
    os.close(os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    with store.connection() as source, closing(sqlite3.connect(destination)) as target:
        source.backup(target)
    with (
        closing(sqlite3.connect(destination)) as saved,
        closing(sqlite3.connect(":memory:")) as restored,
    ):
        saved.backup(restored)
        if (
            restored.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or restored.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise ValueError("Backup verification failed")


def migrate(store: IdentityStore, owner: str, *, backup: Path | None = None) -> Report:
    """No backup path means inspect only. Never guess the owner."""
    with store.connection(write=backup is not None) as db:
        state = store._state(db)
        if not owner or not state or state["owner_id"] != owner:
            raise ValueError("Bootstrap owner required")
        report = Report(owner, activated=state["activated_at"] is not None)
        if report.activated:
            return report
        for row in db.execute(
            "SELECT f.*,k.id FROM user_feedback f "
            "LEFT JOIN knowledge_objects k ON k.id=f.knowledge_id"
        ):
            report.rows += 1
            report.missing += int(row["id"] is None)
            try:
                if (
                    row["rating"] not in ("useful", "not_useful")
                    or datetime.fromisoformat(row["updated_at"]).tzinfo is None
                ):
                    report.invalid += 1
            except (ValueError, TypeError):
                report.invalid += 1
        updates = []
        for item in db.execute(
            "SELECT s.*,k.id FROM importance_scores s "
            "LEFT JOIN knowledge_objects k ON k.id=s.knowledge_id"
        ):
            try:
                score = ImportanceScore.model_validate_json(item["payload_json"])
                if score.knowledge_id != item["id"] or score.final_score != item["final_score"]:
                    raise ValueError("Score mismatch")
                clean = ImportanceScore.model_validate(
                    SQLiteKnowledgeStore._apply_feedback(score.model_dump(mode="json"), None)
                )
                if score != clean:
                    updates.append((clean.final_score, clean.model_dump_json(), clean.knowledge_id))
            except (ValueError, TypeError, KeyError, OverflowError):
                report.invalid += 1
        report.scores = len(updates)
        if backup is None:
            return report
        if report.missing or report.invalid:
            raise ValueError("Repair invalid rows before migrating")
        backup_and_check(store, backup)
        db.execute("""CREATE TABLE account_feedback(
          account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
          knowledge_id TEXT NOT NULL REFERENCES knowledge_objects(id) ON DELETE CASCADE,
          rating TEXT NOT NULL CHECK(rating IN ('useful','not_useful')),updated_at TEXT NOT NULL,
          PRIMARY KEY(account_id,knowledge_id))""")
        db.execute("CREATE INDEX account_feedback_by_item ON account_feedback(knowledge_id)")
        db.execute(
            "INSERT INTO account_feedback SELECT ?,knowledge_id,rating,updated_at "
            "FROM user_feedback",
            (owner,),
        )
        if (
            db.execute("SELECT count(*) FROM account_feedback").fetchone()[0] != report.rows
            or db.execute(
                "SELECT ?,knowledge_id,rating,updated_at "
                "FROM user_feedback EXCEPT SELECT * FROM account_feedback",
                (owner,),
            ).fetchone()
        ):
            raise ValueError("Feedback reconciliation failed")
        db.executemany(
            "UPDATE importance_scores SET final_score=?,payload_json=? WHERE knowledge_id=?",
            updates,
        )
        db.execute("DELETE FROM user_feedback")
        db.execute("""CREATE TRIGGER prevent_global_feedback BEFORE INSERT ON user_feedback
            BEGIN SELECT RAISE(ABORT,'Account feedback required'); END""")
        now = int(time.time())
        db.execute("UPDATE identity_state SET activated_at=? WHERE id=1", (now,))
        store.audit(db, now, "migrate_feedback", owner)
        report.activated = True
        return report
