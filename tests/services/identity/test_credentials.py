import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from argon2 import PasswordHasher

from app.services.identity import credentials as c


@pytest.mark.parametrize("pw", [" " * 15, "😀" * 128, "  dog and tennis  "])
def test_no_truncation_or_trimming(pw):
    h = c.hash_password(pw)
    assert h.startswith("$argon2id$") and c.hash_password(pw) != h
    assert c.verify_password(h, pw) == (True, None)
    assert not c.verify_password(h, pw[:-1])[0]
    assert not c.verify_password(None, pw)[0]


@pytest.mark.parametrize("pw", ["a" * 14, "a" * 129])
def test_length(pw):
    with pytest.raises(ValueError):
        c.hash_password(pw)


def test_upgrade():
    pw = "correct horse in the field"
    old = PasswordHasher(memory_cost=1024, time_cost=1).hash(pw)
    ok, new = c.verify_password(old, pw)
    assert ok and new and c.verify_password(new, pw) == (True, None)


def test_hash_concurrency(monkeypatch):
    lock = threading.Lock()
    active = peak = 0

    class Fake:
        def hash(self, password):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.03)
            with lock:
                active -= 1
            return "encoded"

    monkeypatch.setattr(c, "_hasher", Fake())
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(c.hash_password, ["x" * 25] * 10))
    assert peak == 2
