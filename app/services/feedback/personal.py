"""Request-local feedback. No writes to the shared importance score."""

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from app.models.read_scope import ReadScope, visibility
from app.services.feedback.models import FeedbackRequest, UserFeedback, UserPreferences
from app.services.feedback.service import FeedbackService
from app.services.repository.query_models import RepositoryUnavailableError
from app.storage.knowledge.identity_store import IdentityStore


@dataclass(frozen=True)
class PersonalFeedback:
    store: IdentityStore
    account: str
    scope: ReadScope | None
    guard: Callable[[sqlite3.Connection], None]

    def _check(self, db: sqlite3.Connection) -> None:
        self.guard(db)
        if not db.execute("SELECT 1 FROM identity_state WHERE activated_at IS NOT NULL").fetchone():
            raise RepositoryUnavailableError("Feedback migration required")

    def get_feedback(self, knowledge_id: str) -> UserFeedback:
        return self._item(knowledge_id, None)

    def record_feedback(self, knowledge_id: str, request: FeedbackRequest) -> UserFeedback:
        return self._item(knowledge_id, request)

    def _item(self, key: str, request: FeedbackRequest | None) -> UserFeedback:
        condition, values = visibility(self.scope)
        with self.store.connection(write=request is not None) as db:
            self._check(db)
            row = db.execute(
                "SELECT f.rating,f.updated_at,s.payload_json FROM knowledge_objects k "
                "LEFT JOIN account_feedback f ON k.id=f.knowledge_id AND f.account_id=? "
                "LEFT JOIN importance_scores s ON k.id=s.knowledge_id "
                f"WHERE k.id=? AND k.deleted_at IS NULL AND {condition}",
                [self.account, key, *values],
            ).fetchone()
            if row is None:
                raise LookupError
            rating, stamp, payload = row
            if request is not None and request.rating != rating:
                rating = request.rating
                if rating is None:
                    db.execute(
                        "DELETE FROM account_feedback WHERE account_id=? AND knowledge_id=?",
                        (self.account, key),
                    )
                    stamp = None
                else:
                    stamp = datetime.now(timezone.utc).isoformat()
                    db.execute(
                        "INSERT INTO account_feedback VALUES(?,?,?,?) "
                        "ON CONFLICT(account_id,knowledge_id) DO UPDATE SET "
                        "rating=excluded.rating,updated_at=excluded.updated_at",
                        (self.account, key, rating, stamp),
                    )
            return FeedbackService._view(
                dict(
                    knowledge_id=key,
                    rating=rating,
                    updated_at=stamp,
                    score=json.loads(payload) if payload else None,
                )
            )

    def get_user_preferences(self) -> UserPreferences:
        condition, values = visibility(self.scope)
        with self.store.connection() as db:
            self._check(db)
            rows = db.execute(
                "SELECT f.rating,k.metadata_json FROM account_feedback f "
                "JOIN knowledge_objects k ON k.id=f.knowledge_id "
                f"WHERE f.account_id=? AND k.deleted_at IS NULL AND {condition}",
                [self.account, *values],
            )
            return FeedbackService.preferences_for([dict(r) for r in rows])
