"""Validate the report contract, not just the shell exit code."""

import json
from pathlib import Path

import pytest

from scripts import validate_container as cli


def test_reject_ambiguous_tags():
    with pytest.raises(SystemExit) as error:
        cli.main(["--image", "same", "--proxy-image", "same"])
    assert error.value.code == 2


def test_failed_image_smoke_is_never_success(monkeypatch, capsys):
    def run(*args, **kwargs):
        if args[0] == "git":
            return "abc"
        if args[1:3] == ("image", "inspect"):
            return json.dumps(
                [
                    {
                        "Os": "linux",
                        "Architecture": "amd64",
                        "Size": 1,
                        "Id": "digest",
                        "Config": {
                            "User": "10001:10001",
                            "Labels": {cli.REVISION: "abc"},
                            "Entrypoint": ["/entrypoint.sh"],
                            "Cmd": ["web"],
                        },
                    }
                ]
            )
        if args[0] == cli.sys.executable:
            raise cli.subprocess.CalledProcessError(1, args, stderr="sensitive")
        return ""

    monkeypatch.setattr(cli, "run", run)
    monkeypatch.setattr(cli.platform, "machine", lambda: "x86_64")
    assert cli.main(["--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["sha"] == "abc" and report["platform"] == "linux/amd64"
    assert not report["ok"] and report["checks"][-1]["status"] == "fail"
    assert report["checks"][-1]["name"] == "container_smoke"
    assert "sensitive" not in str(report)


def test_quickstart_and_recovery_links():
    assert "(docs/Deployment.md)" in Path("README.md").read_text()
    doc = Path("docs/Deployment.md").read_text()
    assert "(Accounts.md)" in doc
    assert "docker-compose.dev.yml" in doc
    assert "docker compose down -v" not in doc
