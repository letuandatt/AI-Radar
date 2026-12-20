"""Exercise the actual shell with no deployment, network or service credentials."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(os.name == "nt" or not shutil.which("sh"), reason="POSIX entrypoint")
@pytest.mark.parametrize("mode", ["update", "digest", "mcp"])
def test_modes_do_not_create_data(tmp_path, mode):
    env = {
        "PATH": os.environ["PATH"],
        "PYTHONPATH": str(Path.cwd()),
        "SQLITE_PATH": str(tmp_path / "missing.db"),
        "QDRANT_URL": "http://127.0.0.1:1",
        "QDRANT_API_KEY": "",
        "COHERE_API_KEY": "",
        "MCP_ENABLED": "false",
        "HOME": str(tmp_path),
    }
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
    args = [] if mode == "mcp" else ["--dry-run"]
    result = subprocess.run(
        ["sh", str(Path("docker/entrypoint.sh").resolve()), mode, *args],
        text=True,
        capture_output=True,
        timeout=30,
        env=env,
        cwd=tmp_path,
    )
    assert result.returncode == 0, result.stderr
    assert ("MCP disabled" if mode == "mcp" else "DRY RUN") in result.stdout + result.stderr
    assert not (tmp_path / "missing.db").exists()
