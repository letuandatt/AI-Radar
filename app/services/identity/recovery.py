"""Short-lived reset tokens bound to a verified, active account version."""

import secrets
import sqlite3
import time

from app.core.metrics import active as metrics
from app.services.identity.account_mail import allowed
from app.services.identity.credentials import hash_password
from app.services.identity.limits import keyed, reserve
from app.services.identity.registration import Registration, digest


class Recovery(Registration):
    def dispatch(self, email: str) -> None:
        if not self.sender:
            return
        token = secrets.token_urlsafe(32)
        try:
            with self.store.connection(write=True) as db:
                now = int(time.time())
                row = db.execute(
                    "SELECT id,auth_version FROM accounts WHERE email_key=? "
                    "AND status='active' AND email_verified_at IS NOT NULL",
                    (email,),
                ).fetchone()
                if not row or not allowed(db, email):
                    metrics.get().increment(
                        "account_mail_total", dict(purpose="reset", outcome="blocked")
                    )
                    return
                reserve(db, keyed(self.key, "mail-delay", email), now, 60, 1)
                reserve(db, keyed(self.key, "mail-hour", email), now, 3600, 3)
                db.execute(
                    "DELETE FROM account_challenges WHERE account_id=? OR expires_at<=?",
                    (row["id"], now),
                )
                db.execute(
                    "INSERT INTO account_challenges(token_hash,purpose,account_id,"
                    "auth_version,expires_at) VALUES(?,'reset',?,?,?)",
                    (digest(token), row["id"], row["auth_version"], now + 900),
                )
            self.sender(email, token)
            metrics.get().increment("account_mail_total", dict(purpose="reset", outcome="sent"))
        except Exception:
            metrics.get().increment("account_mail_total", dict(purpose="reset", outcome="failed"))
            # No retry, including an ambiguous submission. Never expose the recipient.
            return

    @staticmethod
    def _active(db: sqlite3.Connection, key: bytes, now: int) -> str | None:
        row = db.execute(
            "SELECT a.id FROM account_challenges c JOIN accounts a ON a.id=c.account_id "
            "WHERE c.token_hash=? AND c.purpose='reset' AND c.consumed_at IS NULL "
            "AND c.expires_at>? AND a.status='active' AND a.auth_version=c.auth_version",
            (key, now),
        ).fetchone()
        return str(row[0]) if row else None

    def reset(self, token: str, password: str) -> bool:
        key = digest(token)
        with self.store.connection() as db:
            if not self.sender or not self._active(db, key, int(time.time())):
                return False
        encoded = hash_password(password)
        with self.store.connection(write=True) as db:
            now = int(time.time())
            uid = self._active(db, key, now)
            if not uid:
                return False
            self.store.change_password(db, uid, encoded, now, "password_reset")
            return True
