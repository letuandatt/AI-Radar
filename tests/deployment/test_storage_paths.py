"""Container paths must not move native storage or shadow code."""

from app.config.settings import Settings
from app.services.repository.bootstrap import build_repository_config
from app.storage.history import HistoryStorage
from app.storage.source_status import SourceStatusStorage


def test_mounted_state_and_explicit_override(tmp_path, monkeypatch):
    for key, factory in (
        ("HISTORY_PATH", HistoryStorage),
        ("SOURCE_STATUS_PATH", SourceStatusStorage),
    ):
        path = tmp_path / "state" / f"{key}.json"
        monkeypatch.setenv(key, str(path))
        assert factory()._file_path == path
        assert factory(tmp_path / "explicit")._file_path == tmp_path / "explicit"
    monkeypatch.setenv("BACKUP_PATH", str(tmp_path / "backups"))
    settings = Settings(
        _env_file=None, qdrant_url="http://qdrant:6333", qdrant_api_key="", cohere_api_key=""
    )
    assert build_repository_config(settings).backup_path == tmp_path / "backups"
