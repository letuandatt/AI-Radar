"""Exercise real SQLite writer contention and rollback."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.storage.knowledge.identity_store import IdentityStore


def test_only_one_owner_and_legacy_rows_unchanged(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE subscribers(email)")
        db.execute("INSERT INTO subscribers VALUES('keep')")

    def attempt(i):
        try:
            return IdentityStore(path).bootstrap(f"{i}@example.org", "test-hash", 10)
        except RuntimeError:
            return None

    with ThreadPoolExecutor(2) as pool:
        owners = list(filter(None, pool.map(attempt, range(2))))
    assert len(owners) == 1
    store = IdentityStore(path)
    store.prepare()
    with store.connection() as db:
        assert db.execute("SELECT email FROM subscribers").fetchone()[0] == "keep"
        assert db.execute("SELECT owner_id FROM identity_state").fetchone()[0] == owners[0]
        assert db.execute("SELECT count(*) FROM accounts").fetchone()[0] == 1
        assert db.execute("SELECT actor_id FROM security_events").fetchone()[0] == owners[0]


def test_faults_do_not_partially_create_admin(tmp_path):
    store = IdentityStore(tmp_path / "db")
    store.prepare()
    with store.connection(write=True) as db:
        db.execute("""CREATE TRIGGER reject BEFORE INSERT ON security_events
            BEGIN SELECT RAISE(ABORT,'rollback'); END""")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE identity_state SET owner_id='missing'")
        with pytest.raises(sqlite3.OperationalError):
            store.prepare()
    with pytest.raises(sqlite3.IntegrityError):
        store.bootstrap("owner@example.org", "test-hash", 1)
    with store.connection(write=True) as db:
        assert not db.execute("SELECT * FROM accounts").fetchall()
        assert db.execute("SELECT owner_id FROM identity_state").fetchone()[0] is None
        db.execute("UPDATE identity_state SET version=20")
    with pytest.raises(RuntimeError):
        store.prepare()


def test_ddl_failure_rolls_back(tmp_path):
    store = IdentityStore(tmp_path / "db")
    with store.connection(write=True, create=True) as db:
        db.execute("CREATE TABLE web_sessions(legacy TEXT)")
    with pytest.raises(sqlite3.OperationalError):
        store.prepare()
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='accounts'").fetchone()
