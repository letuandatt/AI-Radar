"""Create a disposable two-source SQLite repository for upgrade and browser tests."""

import os
from datetime import UTC, datetime
from pathlib import Path

from app.models.knowledge_object import KnowledgeObject
from app.models.metadata import ExtractionResult
from app.services.feedback.migration import migrate
from app.services.identity.credentials import hash_password
from app.storage.knowledge.identity_store import IdentityStore
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore


def seed(path: Path, state: Path, password: str, *, identifiers=None) -> None:
    identifiers = identifiers or {"Public": "Public", "Internal": "Internal"}
    if path.exists() or state.exists():
        raise ValueError("Seed requires an empty test volume")
    path.parent.mkdir(parents=True, exist_ok=True)
    state.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    knowledge = SQLiteKnowledgeStore(path)
    try:
        for source in ("Public", "Internal"):
            knowledge.save_objects(
                [
                    KnowledgeObject(
                        id=identifiers[source],
                        external_id=source,
                        title=f"{source} container story",
                        source_type="rss",
                        source_name=source,
                        source_url="https://example.org",
                        content_text="Container smoke test",
                        content_hash=source,
                        fetched_at=now,
                        created_at=now,
                        published_at=now,
                        metadata=ExtractionResult(
                            summary="Container news",
                            topics=["AI"],
                            entities=[],
                            relevance_score=0.95,
                        ),
                    )
                ]
            )
    finally:
        knowledge.close()
    store = IdentityStore(path)
    encoded = hash_password(password)
    owner = store.bootstrap("owner@example.org", encoded, int(now.timestamp()))
    with store.connection(write=True) as db:
        for name in ("alice", "bob"):
            store.insert_account(db, name + "@example.org", name, encoded, int(now.timestamp()))
        db.execute(
            "INSERT INTO user_feedback VALUES (?,'useful',?)",
            (identifiers["Public"], now.isoformat()),
        )
    migrate(store, owner, backup=path.with_suffix(".backup"))
    state.write_text('{"acquisition_pipeline":"' + now.date().isoformat() + '"}')


def verify(path: Path, state: Path) -> None:
    store = IdentityStore(path)
    store.check_mode(True)
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM accounts").fetchone()[0] == 3
        assert db.execute("SELECT count(*) FROM knowledge_objects").fetchone()[0] == 2
        assert (
            db.execute(
                "SELECT rating FROM account_feedback JOIN identity_state "
                "ON account_id=owner_id WHERE knowledge_id='Public'"
            ).fetchone()[0]
            == "useful"
        )
    assert "acquisition_pipeline" in state.read_text()


if __name__ == "__main__":
    seed(
        Path(os.environ["SQLITE_PATH"]),
        Path(os.environ["SCHEDULER_STATE_PATH"]),
        os.environ["SMOKE_PASSWORD"],
    )
