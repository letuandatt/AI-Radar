import subprocess

from scripts import deploy


def test_plan_is_read_only(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(deploy, "STATE", tmp_path)
    monkeypatch.setattr("sys.argv", ["deploy", "--dry-run"])
    assert deploy.main() == 0
    assert "first installation" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())
    (tmp_path / "current").write_text("/previous")
    assert deploy.main() == 0
    assert "upgrade" in capsys.readouterr().out


def test_preflight_precedes_pulls(monkeypatch, tmp_path):
    monkeypatch.setattr(deploy, "STATE", tmp_path)
    monkeypatch.setenv("RADAR_ISOLATED", "yes")
    monkeypatch.setattr("sys.argv", ["deploy", "--prepare"])
    calls = []

    def fail(*args):
        calls.append(args)
        raise RuntimeError

    monkeypatch.setattr(deploy, "run", fail)
    assert deploy.main() == 1
    assert len(calls) == 1 and "scripts.validate_deployment" in calls[0]
    for name in ("deploy", "rollback", "wait_healthy"):
        subprocess.run(["bash", "-n", f"deploy/{name}.sh"], check=True)
