"""Private SQLite rate buckets shared across workers, using Unix seconds."""

import hmac
import sqlite3


class Limited(Exception):
    def __init__(self, seconds: int):
        self.seconds = seconds


def keyed(key: bytes, kind: str, *values: str) -> bytes:
    return hmac.digest(key, "\0".join((kind, *values)).encode(), "sha256")


def reserve(db: sqlite3.Connection, bucket: bytes, now: int, window: int, limit: int) -> int:
    """Take one place under a write lock. Return the expiry for conditional release."""
    db.execute("DELETE FROM identity_limits WHERE expires_at<=?", (now,))
    row = db.execute("SELECT * FROM identity_limits WHERE bucket=?", (bucket,)).fetchone()
    if row and row["hits"] >= limit:
        raise Limited(row["expires_at"] - now)
    db.execute(
        "INSERT INTO identity_limits VALUES(?,1,?) ON CONFLICT(bucket) DO UPDATE SET hits=hits+1",
        (bucket, now + window),
    )
    return int(row["expires_at"]) if row else now + window
