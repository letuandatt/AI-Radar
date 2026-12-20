"""Revocable sessions. Read requests and dashboard polling never extend idle time."""

import secrets
import sqlite3
import time
from collections.abc import Callable

from app.services.identity.credentials import verify_password
from app.services.identity.limits import keyed, reserve
from app.services.identity.registration import digest
from app.storage.knowledge.identity_store import IdentityStore

IDLE = 1800
MAX_AGE = 43200


class Sessions:
    def __init__(self, store: IdentityStore, key: bytes, clock: Callable[[], float] = time.time):
        self.store, self.key, self.clock = store, key, clock

    @staticmethod
    def read(db: sqlite3.Connection, raw: str, now: int) -> sqlite3.Row | None:
        cursor = db.cursor()
        cursor.row_factory = sqlite3.Row
        row: sqlite3.Row | None = cursor.execute(
            """SELECT a.id,a.role,a.display_name,a.auth_version,s.created_at FROM web_sessions s
            JOIN accounts a ON a.id=s.account_id JOIN identity_state i ON i.id=1
            WHERE s.token_hash=? AND a.status='active' AND s.revoked_at IS NULL
            AND s.auth_version=a.auth_version AND s.epoch=i.session_epoch
            AND s.expires_at>? AND s.last_active>? AND s.created_at<=?""",
            (digest(raw), now, now - IDLE, now),
        ).fetchone()
        return row

    def current(self, raw: str) -> sqlite3.Row | None:
        with self.store.connection() as db:
            return self.read(db, raw, int(self.clock()))

    def login(
        self, email: str, password: str, ip: str, previous: str, *, reauth: bool = False
    ) -> str | None:
        """Reserve before hashing. Only a successful attempt releases its failure slot."""
        pair = keyed(self.key, "login-pair", ip, email)
        with self.store.connection(write=True) as db:
            now = int(self.clock())
            reserve(db, keyed(self.key, "login-ip", ip), now, 900, 30)
            expiry = reserve(db, pair, now, 900, 5)
            row = db.execute("SELECT * FROM accounts WHERE email_key=?", (email,)).fetchone()
        ok, upgrade = verify_password(row["password_hash"] if row else None, password)
        with self.store.connection(write=True) as db:
            now = int(self.clock())
            if (
                not ok
                or (
                    reauth
                    and (
                        not (live := self.read(db, previous, now))
                        or not row
                        or live["id"] != row["id"]
                    )
                )
                or not row
                or row["status"] != "active"
                or not db.execute(
                    "SELECT 1 FROM accounts WHERE id=? AND status='active' AND auth_version=?"
                    " AND password_hash=?",
                    (row["id"], row["auth_version"], row["password_hash"]),
                ).fetchone()
            ):
                self.store.audit(db, now, "reauthenticate" if reauth else "login", None, "denied")
                return None
            db.execute(
                "UPDATE identity_limits SET hits=hits-1 WHERE bucket=? AND expires_at=?",
                (pair, expiry),
            )
            uid = row["id"]
            if upgrade:
                db.execute(
                    "UPDATE accounts SET password_hash=?,updated_at=? WHERE id=?",
                    (upgrade, now, uid),
                )
            db.execute(
                "DELETE FROM web_sessions WHERE expires_at<=? OR revoked_at IS NOT NULL"
                " OR last_active<=? OR token_hash=?",
                (now, now - IDLE, digest(previous)),
            )
            raw = secrets.token_urlsafe(32)
            db.execute(
                """INSERT INTO web_sessions
                (token_hash,account_id,auth_version,epoch,created_at,last_active,expires_at)
                SELECT ?,?,?,session_epoch,?,?,? FROM identity_state WHERE id=1""",
                (digest(raw), uid, row["auth_version"], now, now, now + MAX_AGE),
            )
            self.store.audit(db, now, "reauthenticate" if reauth else "login", uid)
            return raw

    def logout(self, raw: str, *, all_devices: bool) -> bool:
        """Revocation and its audit record share a write lock."""
        with self.store.connection(write=True) as db:
            now = int(self.clock())
            current = self.read(db, raw, now)
            if current is None:
                return False
            uid = current["id"]
            if all_devices:
                db.execute("UPDATE accounts SET auth_version=auth_version+1 WHERE id=?", (uid,))
                db.execute("UPDATE web_sessions SET revoked_at=? WHERE account_id=?", (now, uid))
            else:
                db.execute(
                    "UPDATE web_sessions SET revoked_at=? WHERE token_hash=?", (now, digest(raw))
                )
            self.store.audit(db, now, "logout_all" if all_devices else "logout", uid)
            return True
