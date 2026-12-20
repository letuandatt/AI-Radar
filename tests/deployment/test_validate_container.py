import json
import subprocess

import pytest

from scripts import validate_container as cli


@pytest.mark.parametrize("error", ["timeout", "missing", "mismatch", None])
def test_selected_image(monkeypatch, capsys, error):
    calls = []

    def fake(*cmd, **kwargs):
        calls.append(cmd)
        if cmd[0] == "git":
            return "head"
        if cmd[1:3] == ("image", "inspect"):
            if error == "timeout":
                raise subprocess.TimeoutExpired("private", 1)
            if error == "missing":
                raise FileNotFoundError("private")
            return json.dumps(
                [
                    {
                        "Os": "linux",
                        "Architecture": "amd64",
                        "Size": 42,
                        "Id": "test",
                        "Config": {
                            "User": "10001:10001",
                            "Labels": {cli.REVISION: "other" if error else "head"},
                            "Entrypoint": ["/entrypoint.sh"],
                            "Cmd": ["web"],
                        },
                    }
                ]
            )
        if "pytest" in cmd:
            return 'RADAR_SAMPLE {"startup_seconds":1}\nRADAR_UPGRADE_OK'
        return ""

    monkeypatch.setattr(cli, "run", fake)
    monkeypatch.setattr(cli.platform, "machine", lambda: "x86_64")
    assert cli.main(["--image", "chosen:ci", "--json", "--skip-build"]) == int(bool(error))
    raw = capsys.readouterr().out
    assert "private" not in raw
    report = json.loads(raw)
    assert report["ok"] is (error is None)
    assert ("docker", "image", "inspect", "chosen:ci") in calls
    assert all("buildx" not in cmd for cmd in calls)
    if not error:
        assert report["size_bytes"] == 42
        assert any("chosen:ci" in cmd and "run" in cmd for cmd in calls)
