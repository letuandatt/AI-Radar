"""Mode dispatch is independent of Docker and never consumes options."""

import os
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from app.api.config import WebConfig
from app.api.factory import create_app


@pytest.mark.parametrize(
    "mode,module",
    [
        ("update", "update_knowledge"),
        ("digest", "send_digest"),
        ("mcp", "mcp_server"),
        ("accounts", "manage_accounts"),
        ("unknown", None),
    ],
)
def test_dispatch(mode, module, tmp_path):
    if not shutil.which("sh") or os.name == "nt":
        pytest.skip("POSIX script")
    fake = tmp_path / "python"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\nexit 17\n')
    fake.chmod(0o755)
    got = subprocess.run(
        ["sh", "docker/entrypoint.sh", mode, "--dry-run", "two words"],
        env={"PATH": f"{tmp_path}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
    )
    if module:
        assert got.returncode == 17
        assert got.stdout.splitlines() == ["-m", "scripts." + module, "--dry-run", "two words"]
    else:
        assert got.returncode == 2 and not got.stdout


def test_liveness_is_exact_and_loopback_only():
    app = create_app(config=WebConfig(_env_file=None))
    origin = "http://127.0.0.1:8000"
    c = TestClient(app, base_url=origin, client=("127.0.0.1", 4444))
    path = "/_internal/live"
    assert c.get(path).json() == {"status": "ok"}
    assert path not in app.openapi()["paths"]
    assert c.get(path + "?x=1").status_code == 404
    assert c.get("/%5Finternal/live").status_code == 404
    assert c.post(path).status_code == 404
    for key in ("Forwarded", "X-Forwarded-For", "Host", "Origin"):
        assert c.get(path, headers={key: "attacker"}).status_code == 404
    assert TestClient(app, base_url=origin).get(path).status_code == 404
