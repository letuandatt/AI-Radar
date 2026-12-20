import subprocess
import sys
from pathlib import Path


def test_ignored_secrets():
    for path, expected in (
        (".env.production", 0),
        (".env.production.private", 0),
        (".deploy/web.key", 0),
        (".env.production.example", 1),
    ):
        assert (
            subprocess.run(["git", "check-ignore", "--no-index", "-q", path]).returncode == expected
        )


def test_failed_validation_never_echoes_env(tmp_path):
    marker = "S33_PRIVATE_MARKER"
    f = tmp_path / ".env.production"
    f.write_text("WEB_CSRF_SECRET=" + marker)
    f.chmod(0o600)
    result = subprocess.run(
        [sys.executable, "-m", "scripts.validate_deployment", "--production", "--json"],
        env={"PYTHONPATH": str(Path.cwd())},
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1 and marker not in result.stdout + result.stderr
