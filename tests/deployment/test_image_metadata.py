"""Run against a selected local image only, always with fresh test volumes."""

import json
import os
import secrets
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest

from tests.deployment.seed import seed, verify


def test_account_upgrade_fixture(tmp_path):
    path = tmp_path / "knowledge/knowledge.db"
    state = tmp_path / "state/scheduler.json"
    seed(path, state, secrets.token_urlsafe(24))
    verify(path, state)
    with pytest.raises(ValueError):
        seed(path, state, "unused")


def docker(*args, data=None, check=True):
    return subprocess.run(
        ["docker", *args], check=check, input=data, capture_output=True, text=True, timeout=180
    )


@pytest.mark.integration
@pytest.mark.skipif(
    not os.getenv("RADAR_TEST_IMAGE"), reason="Set RADAR_TEST_IMAGE to a test build"
)
def test_reuse_volume_with_new_code():
    image = os.environ["RADAR_TEST_IMAGE"]
    meta = json.loads(docker("image", "inspect", image).stdout)[0]["Config"]
    assert meta["User"] == "10001:10001"
    assert meta["Entrypoint"] == ["/entrypoint.sh"]
    docker("compose", "config", "-q")
    suffix = uuid4().hex
    volume = "radar-test-" + suffix
    old = "radar-old:" + suffix
    common = [
        "run",
        "--rm",
        "--network=none",
        "--read-only",
        "--entrypoint",
        "python",
        "-i",
        "-v",
        volume + ":/var/lib/ai-radar",
    ]
    fixture = Path("tests/deployment/seed.py").read_text()
    docker("volume", "create", volume)
    try:
        # Put a marker inside the old storage module itself, not in the volume.
        docker(
            "build",
            "-t",
            old,
            "-",
            data=f"FROM {image}\nUSER root\n"
            "RUN echo 'OLD_BUILD = True' >> app/storage/__init__.py\nUSER 10001:10001\n",
        )
        docker(
            *common,
            old,
            "-",
            data="import app.storage, secrets, os\n"
            "assert app.storage.OLD_BUILD\nos.environ['SMOKE_PASSWORD']=secrets.token_urlsafe()\n"
            + fixture,
        )
        docker(
            *common,
            image,
            "-",
            data=fixture.split("if __name__")[0]
            + "import app.storage\nassert not hasattr(app.storage,'OLD_BUILD')\n"
            "verify(Path(os.environ['SQLITE_PATH']),Path(os.environ['SCHEDULER_STATE_PATH']))\n",
        )
        denied = docker(
            *common,
            "--user",
            "10002:10002",
            image,
            "-c",
            "open('/var/lib/ai-radar/forbidden','w')",
            check=False,
        )
        assert denied.returncode and "PermissionError" in denied.stderr
        print("RADAR_UPGRADE_OK")
    finally:
        docker("volume", "rm", volume, check=False)
        docker("image", "rm", old, check=False)
