"""Verify the exact reviewed edition in the same transaction as a delivery claim."""

import hashlib
import json
import sqlite3
from dataclasses import dataclass

from app.models.read_scope import ReadScope
from app.services.digest.formatter import digest_message
from app.services.identity.reviews import snapshot
from app.services.notification.models import NotificationMessage
from app.storage.knowledge.email_schema import EMAIL_DDL
from app.storage.knowledge.identity_store import IdentityStore


@dataclass(frozen=True)
class Publication:
    scope: ReadScope
    origin: str
    ready: bool

    def fingerprint(self) -> str:
        data = json.dumps([1, sorted(self.scope.sources), self.origin, self.ready])
        return hashlib.sha256(data.encode()).hexdigest()

    def install(self, store: IdentityStore) -> None:
        with store.connection(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS account_suppression(
                email TEXT PRIMARY KEY,reason TEXT NOT NULL)""")
            for statement in EMAIL_DDL.split(";"):
                if statement.strip():
                    db.execute(statement)
            db.execute("""CREATE TABLE IF NOT EXISTS account_delivery_preferences(
                account_id TEXT PRIMARY KEY REFERENCES accounts(id),
                email TEXT NOT NULL UNIQUE REFERENCES subscribers(email),
                enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
                changed_at INTEGER NOT NULL,source TEXT NOT NULL)""")
            db.execute(
                "CREATE TABLE IF NOT EXISTS publication_policy(id INTEGER "
                "PRIMARY KEY,hash TEXT NOT NULL)"
            )
            db.execute(
                "INSERT OR REPLACE INTO publication_policy VALUES(1,?)", (self.fingerprint(),)
            )

    def reviewed_message(self, db: sqlite3.Connection, message: NotificationMessage) -> bool:
        if not self.ready or not message.digest_date:
            return False
        if not db.execute(
            "SELECT 1 FROM publication_policy WHERE id=1 AND hash=?", (self.fingerprint(),)
        ).fetchone():
            return False
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='digest_reviews'").fetchone():
            return False
        approval = db.execute(
            "SELECT fingerprint FROM digest_reviews WHERE day=? AND digest_id=?",
            (message.digest_date, message.digest_id),
        ).fetchone()
        if not approval:
            return False
        try:
            current = snapshot(db, message.digest_date, self.scope)
            return approval[0] == current.fingerprint and digest_message(current.digest) == message
        except (ValueError, TypeError, KeyError, OverflowError):
            return False
