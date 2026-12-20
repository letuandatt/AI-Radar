"""Short SQLite transactions shared by the account CLI and Web API."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from app.core.metrics import audit_failures
from app.storage.knowledge.identity_schema import DDL, VERSION


class IdentityStore:
    """Explicit bootstrap is the only operation allowed to create a database."""

    def __init__(self, path: str | Path):
        self.path = Path(path).resolve()

    @contextmanager
    def connection(
        self, *, write: bool = False, create: bool = False
    ) -> Iterator[sqlite3.Connection]:
        mode = "rwc" if create else "rw" if write else "ro"
        db = sqlite3.connect(self.path.as_uri() + "?mode=" + mode, uri=True, timeout=1)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        finally:
            db.close()

    @staticmethod
    def _state(db: sqlite3.Connection) -> sqlite3.Row | None:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='identity_state'").fetchone():
            return None
        row: sqlite3.Row | None = db.execute("SELECT * FROM identity_state WHERE id=1").fetchone()
        if not row or row["version"] != VERSION:
            raise RuntimeError("Unsupported identity schema")
        return row

    def prepare(self) -> None:
        """Apply all DDL atomically, without committing unrelated migrations."""
        with self.connection(write=True, create=True) as db:
            if self._state(db) is None:
                for statement in DDL:
                    db.execute(statement)
                db.execute("INSERT INTO identity_state(id,version) VALUES(1,?)", (VERSION,))

    def check_mode(self, accounts: bool) -> None:
        """Refuse accidental legacy access after the data cutover."""
        with self.connection() as db:
            row = self._state(db)
            if not accounts:
                if row and row["activated_at"] is not None:
                    raise RuntimeError("This database requires accounts mode")
                return
            if (
                not row
                or not row["owner_id"]
                or not db.execute(
                    "SELECT 1 FROM accounts WHERE role='admin' AND status='active'"
                ).fetchone()
            ):
                raise RuntimeError("Bootstrap an active administrator before starting accounts")

    @staticmethod
    @audit_failures
    def audit(
        db: sqlite3.Connection,
        now: int,
        action: str,
        actor: str | None,
        outcome: str = "ok",
        *,
        target: str | None = None,
        change: tuple[str, str] | None = None,
    ) -> None:
        cursor = db.execute(
            "INSERT INTO security_events(occurred_at,actor_id,target_id,action,outcome,"
            "request_id) VALUES(?,?,?,?,?,?)",
            (now, actor, target or actor, action, outcome, str(uuid4())),
        )
        if change:
            before, after = change
            if {before, after} - {"active", "disabled", "admin", "user", "paused", "enabled"}:
                raise ValueError("Invalid audit change")
            db.execute(
                "INSERT INTO security_changes VALUES(?,?,?)", (cursor.lastrowid, before, after)
            )
        db.execute(
            "DELETE FROM security_events WHERE id IN (SELECT id FROM security_events "
            "WHERE occurred_at<? ORDER BY occurred_at LIMIT 100)",
            (now - 90 * 86400,),
        )

    @staticmethod
    def insert_account(
        db: sqlite3.Connection,
        email: str,
        name: str,
        encoded: str,
        now: int,
        *,
        admin: bool = False,
    ) -> str:
        uid = str(uuid4())
        db.execute(
            "INSERT INTO accounts(id,email_key,display_name,password_hash,role,status,"
            "email_verified_at,created_at,updated_at) VALUES(?,?,?,?,?,'active',?,?,?)",
            (uid, email, name, encoded, "admin" if admin else "user", now, now, now),
        )
        return uid

    def bootstrap(self, email: str, encoded: str, now: int) -> str:
        """Claim the old repository once, with the operator physically present."""
        self.prepare()
        with self.connection(write=True) as db:
            state = self._state(db)
            if not state or state["owner_id"] or db.execute("SELECT 1 FROM accounts").fetchone():
                raise RuntimeError("Already initialized")
            uid = self.insert_account(db, email, "Administrator", encoded, now, admin=True)
            db.execute("UPDATE identity_state SET owner_id=? WHERE id=1", (uid,))
            self.audit(db, now, "bootstrap", uid)
            return uid

    def prepare_quota(self) -> None:
        """Additive for existing A1 databases. No schema work on read requests."""
        with self.connection(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS security_changes(
                event_id INTEGER PRIMARY KEY REFERENCES security_events(id) ON DELETE CASCADE,
                old_value TEXT NOT NULL,new_value TEXT NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS event_order ON security_events(occurred_at,id)")
            db.execute("""CREATE TABLE IF NOT EXISTS chat_quota(
                account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                utc_day INTEGER NOT NULL,used INTEGER NOT NULL CHECK(used>=0),
                PRIMARY KEY(account_id,utc_day))""")

    @staticmethod
    def invalidate(db: sqlite3.Connection, uid: str, now: int) -> None:
        db.execute(
            "UPDATE accounts SET auth_version=auth_version+1,updated_at=? WHERE id=?", (now, uid)
        )
        db.execute(
            "UPDATE web_sessions SET revoked_at=? WHERE account_id=? AND revoked_at IS NULL",
            (now, uid),
        )
        db.execute("DELETE FROM account_challenges WHERE account_id=?", (uid,))

    @classmethod
    def change_password(
        cls, db: sqlite3.Connection, uid: str, encoded: str, now: int, action: str
    ) -> None:
        db.execute("UPDATE accounts SET password_hash=? WHERE id=?", (encoded, uid))
        cls.invalidate(db, uid, now)
        cls.audit(db, now, action, uid)
