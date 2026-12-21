import subprocess

import pytest

from scripts.deploy import compatible


def test_schema_is_a_hard_gate():
    compatible("a" * 64, "a" * 64)
    for previous in ("", "b" * 64):
        with pytest.raises(ValueError):
            compatible("a" * 64, previous)


def test_no_implicit_restore():
    assert subprocess.run(
        ["deploy/rollback.sh", "--dry-run"], capture_output=True
    ).stdout.startswith(b"rollback")
    assert (
        subprocess.run(
            ["python", "-m", "scripts.restore", "--apply"], capture_output=True
        ).returncode
        == 2
    )
