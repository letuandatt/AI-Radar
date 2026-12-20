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


def test_deploy_excludes_concurrent_backup(monkeypatch, tmp_path):
    import pytest

    pytest.importorskip("fcntl")
    monkeypatch.setattr(deploy, "STATE", tmp_path)
    with deploy.maintenance(), pytest.raises(BlockingIOError), deploy.maintenance():
        pytest.fail("second lock acquired")


def test_rollback_rejects_config_drift(monkeypatch, tmp_path):
    import pytest

    monkeypatch.setattr(deploy, "STATE", tmp_path)
    (tmp_path / ".deploy").mkdir()
    for name in (
        ".env.production",
        ".deploy/release.json",
        "docker-compose.yml",
        "docker-compose.prod.yml",
    ):
        (tmp_path / name).write_text("approved")
    deploy.record("previous-config", deploy.fingerprint(tmp_path))
    deploy.check_release(tmp_path, "previous")
    (tmp_path / ".env.production").write_text("changed")
    with pytest.raises(ValueError):
        deploy.check_release(tmp_path, "previous")
