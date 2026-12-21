"""Batch startup must expose INFO logs before loading settings/bootstrap."""

import logging
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.update_knowledge import main


def test_logging_is_initialized_before_settings(monkeypatch, caplog):
    from app.config import settings as config

    root = logging.getLogger()
    previous_level = root.level

    def settings():
        logging.getLogger("batch_startup_probe").info("startup is visible")
        raise RuntimeError("settings probe")

    monkeypatch.setattr(config, "get_settings", settings)
    try:
        root.setLevel(logging.WARNING)
        with pytest.raises(RuntimeError, match="settings probe"):
            main(["--analysis-only"])
        assert "startup is visible" in caplog.text
    finally:
        root.setLevel(previous_level)


def test_workflow_dry_run_on_clean_runner(tmp_path):
    script = Path(__file__).resolve().parents[2] / "scripts" / "update_knowledge.py"
    result = subprocess.run(
        [sys.executable, "-I", "-S", str(script), "--dry-run"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "DRY RUN OK" in result.stdout
    assert not list(tmp_path.iterdir())
