import subprocess
from pathlib import Path

import pytest
import yaml

from scripts.release_manifest import gate

SHA = "a" * 40
MAIN = "refs/heads/main"


@pytest.mark.parametrize("tag", ["", "v1.0.0", "1.0", "01.0.1", "1.0.0;cmd", "1.0.0-rc"])
def test_invalid_promotion(tag):
    with pytest.raises(ValueError):
        gate(MAIN, SHA, SHA, "production", tag, "123")


def test_approved_dispatch(monkeypatch):
    gate("refs/heads/develop", SHA, SHA, "staging", "", "")
    monkeypatch.setattr("scripts.release_manifest.output", lambda *a: SHA)
    gate(MAIN, SHA, SHA, "production", "1.0.0", "123")
    for branch, head, revision in [
        (MAIN, SHA, "b" * 40),
        (MAIN, "b" * 40, "b" * 40),
        ("refs/heads/develop", SHA, SHA),
    ]:
        with pytest.raises(ValueError):
            gate(branch, head, revision, "production", "1.0.0", "123")


def test_manual_only_and_forced_command():
    raw = Path(".github/workflows/deploy.yml").read_text()
    workflow = yaml.safe_load(raw)
    assert set(workflow[True]) == {"workflow_dispatch"}
    assert raw.count("packages: write") == 1 and "StrictHostKeyChecking=yes" in raw
    assert workflow["jobs"]["publish"]["permissions"]["packages"] == "write"
    assert "environment" in workflow["jobs"]["deploy"]
    assert "latest" not in raw and "ssh-keyscan" not in raw
    hook = Path("deploy/receive.sh").read_text()
    assert hook.index("gpgv ") < hook.index("deploy/deploy.sh")
    subprocess.run(["bash", "-n", "deploy/receive.sh"], check=True)
