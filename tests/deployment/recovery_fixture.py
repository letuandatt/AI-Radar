"""Executed only inside the second disposable app container, reading a synthetic tar."""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from scripts import manage_accounts


def recover():
    os.umask(0o077)
    root = Path("/var/lib/ai-radar")
    scratch = root / "recovery"
    scratch.mkdir(mode=0o700)
    plan = json.loads(os.environ["RECOVERY_PLAN"])
    target = scratch / "restored"
    (scratch / "control.json").write_text(json.dumps(plan))
    (scratch / "backup.tar").write_bytes(sys.stdin.buffer.read())
    os.environ.update(
        RADAR_ISOLATED="yes", RADAR_WRITERS_STOPPED="yes", RADAR_RESTORE_ROOT=str(scratch)
    )
    args = [
        sys.executable,
        "-m",
        "scripts.restore",
        "--manifest",
        str(scratch / "control.json"),
        "--target",
        str(target),
    ]
    subprocess.run(args, check=True)
    assert not target.exists()
    subprocess.run([*args, "--yes"], check=True)
    db = target / "knowledge/knowledge.db"
    with sqlite3.connect(db) as conn:
        assert not conn.execute("SELECT 1 FROM web_sessions").fetchone()
        assert not conn.execute("SELECT 1 FROM account_challenges").fetchone()
        owner = conn.execute("SELECT owner_id FROM identity_state").fetchone()[0]
        conn.execute("UPDATE accounts SET status='disabled' WHERE id=?", (owner,))
    conn.close()
    # Drive the very same recovery CLI without exposing a password on argv or stdout.
    os.environ["SQLITE_PATH"] = str(db)
    with (
        patch.object(sys.stdin, "isatty", return_value=True),
        patch.object(manage_accounts, "getpass", return_value=os.environ["NEW_PASSWORD"]),
        patch.object(sys, "argv", ["manage_accounts", "recover-admin", "--admin-id", owner]),
    ):
        assert manage_accounts.main() == 0
    for folder in target.iterdir():
        destination = root / folder.name
        if destination.exists():
            assert not any(destination.iterdir())
            destination.rmdir()
        folder.rename(destination)
    assert not (root / "search/bm25_index.pkl").exists()


if __name__ == "__main__":
    recover()
