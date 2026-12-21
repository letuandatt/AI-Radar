"""Email ownership precedes account creation."""

import hashlib
import logging
import secrets
import sqlite3
import time
from collections.abc import Callable

from app.core.metrics import active as metrics
from app.services.identity.account_mail import allowed
from app.services.identity.credentials import hash_password
from app.services.identity.limits import Limited, keyed, reserve
from app.storage.knowledge.identity_store import IdentityStore


def digest(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


class Registration:
    def __init__(self, store: IdentityStore, key: bytes, sender: Callable[[str, str], None] | None):
        self.store, self.key, self.sender = store, key, sender
        if sender is None:
            with store.connection(write=True) as db:
                db.execute("DELETE FROM account_challenges WHERE purpose='register'")

    def accept(self, ip: str) -> None:
        with self.store.connection(write=True) as db:
            reserve(db, keyed(self.key, "register-ip", ip), int(time.time()), 3600, 10)

    def dispatch(self, email: str) -> None:
        """Executed by a background task. No exception or payload goes into HTTP logs."""
        if self.sender is None:
            return
        token = secrets.token_urlsafe(32)
        try:
            with self.store.connection(write=True) as db:
                now = int(time.time())
                db.execute("DELETE FROM account_challenges WHERE expires_at<=?", (now,))
                if (
                    not allowed(db, email)
                    or db.execute("SELECT 1 FROM accounts WHERE email_key=?", (email,)).fetchone()
                ):
                    metrics.get().increment(
                        "account_mail_total", dict(purpose="register", outcome="blocked")
                    )
                    return
                reserve(db, keyed(self.key, "mail-delay", email), now, 60, 1)
                reserve(db, keyed(self.key, "mail-hour", email), now, 3600, 3)
                db.execute(
                    "DELETE FROM account_challenges WHERE email_key=? AND purpose='register'",
                    (email,),
                )
                db.execute(
                    "INSERT INTO account_challenges(token_hash,purpose,email_key,expires_at)"
                    " VALUES(?,'register',?,?)",
                    (digest(token), email, now + 1800),
                )
            self.sender(email, token)
            metrics.get().increment("account_mail_total", dict(purpose="register", outcome="sent"))
        except Limited:
            metrics.get().increment(
                "account_mail_total", dict(purpose="register", outcome="blocked")
            )
            return
        except Exception:
            metrics.get().increment(
                "account_mail_total", dict(purpose="register", outcome="failed")
            )
            logging.getLogger(__name__).warning("Registration dispatch unavailable")

    @staticmethod
    def _pending(db: sqlite3.Connection, token: bytes, now: int) -> sqlite3.Row | None:
        row: sqlite3.Row | None = db.execute(
            "SELECT email_key FROM account_challenges WHERE token_hash=? AND purpose='register'"
            " AND consumed_at IS NULL AND expires_at>? AND NOT EXISTS"
            " (SELECT 1 FROM accounts WHERE email_key=account_challenges.email_key)",
            (token, now),
        ).fetchone()
        return row

    def verify(self, token: str, name: str, password: str) -> bool:
        """Recheck token after hashing so concurrent verification has exactly one winner."""
        if self.sender is None:
            return False
        key = digest(token)
        with self.store.connection() as db:
            if not self._pending(db, key, int(time.time())):
                return False
        encoded = hash_password(password)
        with self.store.connection(write=True) as db:
            now = int(time.time())
            row = self._pending(db, key, now)
            if not row:
                return False
            email = row["email_key"]
            uid = self.store.insert_account(db, email, name, encoded, now)
            db.execute(
                "UPDATE account_challenges SET consumed_at=? "
                "WHERE email_key=? AND purpose='register'",
                (now, email),
            )
            self.store.audit(db, now, "register", uid)
            return True
