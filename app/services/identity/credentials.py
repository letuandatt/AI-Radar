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


def verify_password(encoded: str | None, password: str) -> tuple[bool, str | None]:
    """Perform equivalent hashing work for an unknown address, with bounded memory."""
    from argon2 import exceptions, extract_parameters

    if not encoded:
        hash_password(password)
        return False, None
    try:
        with _slots:
            _hasher.verify(encoded, password)
            params = extract_parameters(encoded)
            upgrade = _hasher.check_needs_rehash(encoded) and (
                params.type != Type.ID
                or params.memory_cost <= _hasher.memory_cost
                and params.time_cost <= _hasher.time_cost
            )
            return True, _hasher.hash(password) if upgrade else None
    except (exceptions.InvalidHashError, exceptions.VerificationError):
        return False, None
