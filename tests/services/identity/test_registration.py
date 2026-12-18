import sqlite3
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from app.services.identity.registration import Registration
from app.storage.knowledge.identity_store import IdentityStore

EMAIL = "a@example.org"
PW = "never stored: password"


@pytest.fixture
def signup(tmp_path):
    store = IdentityStore(tmp_path / "signup.db")
    store.bootstrap("owner@example.org", "example", 1)
    return Registration(store, b"a" * 32, Mock())


def test_one_time_token_single_winner(signup, caplog):
    signup.dispatch(EMAIL)
    token = signup.sender.call_args.args[1]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: signup.verify(token, "Reader", PW), range(2)))
    assert sorted(results) == [False, True]
    with signup.store.connection() as db:
        assert (
            db.execute("SELECT role FROM accounts WHERE email_key=?", (EMAIL,)).fetchone()[0]
            == "user"
        )
        assert not list(db.execute("SELECT * FROM web_sessions"))
    for item in [token, PW]:
        assert item.encode() not in signup.store.path.read_bytes()
    assert all(item not in caplog.text for item in [EMAIL, token, PW])


def test_expiry_resend_and_disabled(signup, monkeypatch):
    now = 1000
    monkeypatch.setattr("app.services.identity.registration.time.time", lambda: now)
    signup.dispatch(EMAIL)
    token = signup.sender.call_args.args[1]
    signup.dispatch(EMAIL)
    assert signup.sender.call_count == 1
    now += 1800
    assert not signup.verify(token, "Reader", PW)
    signup.dispatch(EMAIL)
    second = signup.sender.call_args.args[1]
    now += 61
    signup.dispatch(EMAIL)
    assert not signup.verify(second, "Reader", PW)
    last = signup.sender.call_args.args[1]
    Registration(signup.store, b"a" * 32, None)
    assert not signup.verify(last, "Reader", PW)


def test_purpose_and_atomicity(signup):
    signup.dispatch(EMAIL)
    token = signup.sender.call_args.args[1]
    with signup.store.connection(write=True) as db:
        db.execute(
            "UPDATE account_challenges SET purpose='reset', auth_version=1,"
            "account_id=(SELECT owner_id FROM identity_state)"
        )
    assert not signup.verify(token, "Reader", PW)
    with signup.store.connection(write=True) as db:
        db.execute("UPDATE account_challenges SET purpose='register',account_id=NULL")
        db.execute(
            "CREATE TRIGGER bad BEFORE INSERT ON security_events "
            "BEGIN SELECT RAISE(ABORT,'failed'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        signup.verify(token, "Reader", PW)
    with signup.store.connection() as db:
        assert not db.execute("SELECT 1 FROM accounts WHERE role='user'").fetchone()
        assert not db.execute("SELECT consumed_at FROM account_challenges").fetchone()[0]
