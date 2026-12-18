from concurrent.futures import ThreadPoolExecutor

import pytest
from argon2 import PasswordHasher

from app.services.identity.limits import Limited
from app.services.identity.sessions import IDLE, MAX_AGE, Sessions
from app.storage.knowledge.identity_store import IdentityStore

USER = "one@example.org"
PW = "customer sample password"


@pytest.fixture
def sessions(tmp_path):
    db = IdentityStore(tmp_path / "db")
    db.bootstrap(USER, PasswordHasher(memory_cost=1024, time_cost=1).hash(PW), 1)
    return Sessions(db, b"x" * 32, lambda: 100)


def test_rehash_restart_poll_and_cleanup(sessions):
    token = sessions.login(USER, PW, "127.0.0.1", "")
    with sessions.store.connection() as db:
        encoded = db.execute("SELECT password_hash FROM accounts").fetchone()[0]
        assert "m=19456,t=2,p=1" in encoded
    restarted = Sessions(sessions.store, sessions.key, lambda: 100 + IDLE - 1)
    assert restarted.current(token)["role"] == "admin"
    restarted.clock = lambda: 100 + IDLE
    assert not restarted.current(token)
    assert restarted.login(USER, PW, "127.0.0.1", "")
    with sessions.store.connection() as db:
        assert db.execute("SELECT count(*) FROM web_sessions").fetchone()[0] == 1


@pytest.mark.parametrize(
    "action",
    [
        "UPDATE accounts SET status='disabled'",
        "UPDATE accounts SET auth_version=2",
        "UPDATE identity_state SET session_epoch=2",
        f"UPDATE web_sessions SET last_active={MAX_AGE + 99}",
    ],
)
def test_revocation_and_absolute_limit(sessions, action):
    token = sessions.login(USER, PW, "network", "")
    with sessions.store.connection(write=True) as db:
        db.execute(action)
    if "last_active" in action:
        sessions.clock = lambda: 100 + MAX_AGE
    assert sessions.current(token) is None


def test_limit_before_hash_across_workers(sessions, monkeypatch):
    count = []

    def verify(*a):
        count.append(1)
        return False, None

    monkeypatch.setattr("app.services.identity.sessions.verify_password", verify)

    def attempt(_):
        try:
            Sessions(sessions.store, sessions.key, sessions.clock).login(USER, PW, "ip", "")
        except Limited as e:
            return e.seconds

    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(attempt, range(9))).count(900) == 4
    assert len(count) == 5
    sessions.clock = lambda: 1000
    for i in range(30):
        sessions.login(str(i), PW, "ip", "")
    with pytest.raises(Limited):
        sessions.login("another", PW, "ip", "")
