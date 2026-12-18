"""Password operations for local bootstrap and web accounts."""

from threading import BoundedSemaphore

from argon2 import PasswordHasher, Type

_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1, type=Type.ID)
_slots = BoundedSemaphore(2)


def hash_password(password: str) -> str:
    """Hash exactly the submitted characters. Never strip or silently truncate."""
    if not 15 <= len(password) <= 128 or len(password.encode()) > 512:
        raise ValueError("Password must be 15–128 characters")
    with _slots:
        return _hasher.hash(password)
