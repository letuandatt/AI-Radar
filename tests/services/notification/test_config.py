import pytest
from pydantic import ValidationError
from pydantic_settings import SettingsError

from app.config.settings import Settings
from app.services.notification.config import NotificationConfig


def settings(**values):
    return Settings(cohere_api_key="", qdrant_url="", qdrant_api_key="", **values)


def test_defaults_and_precedence(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert settings().notification == NotificationConfig(
        enabled_channels=["log"], max_attempts=3, retry_backoff_seconds=2, history_limit=100
    )
    env = tmp_path / ".env"
    env.write_text('NOTIFICATION_ENABLED_CHANNELS=["email"]\nNOTIFICATION_HISTORY_LIMIT=5\n')
    assert settings().notification.enabled_channels == ["email"]
    monkeypatch.setenv("NOTIFICATION_ENABLED_CHANNELS", "[]")
    assert settings().notification.enabled_channels == []
    assert settings().notification.history_limit == 5
    env.write_text("NOTIFICATION_HISTORY_LIMT=3")
    with pytest.raises(ValidationError):
        settings()


@pytest.mark.parametrize(
    "invalid", ['["email","email"]', '["other"]', '"log"', "log", "null", "{}"]
)
def test_invalid_json(monkeypatch, invalid):
    monkeypatch.setenv("NOTIFICATION_ENABLED_CHANNELS", invalid)
    with pytest.raises((SettingsError, ValidationError)):
        settings(_env_file=None)


@pytest.mark.parametrize(
    ("name", "low", "high"),
    [("max_attempts", 1, 10), ("history_limit", 1, 500), ("retry_backoff_seconds", 0, 60)],
)
def test_bounds(name, low, high):
    for n in (low, high):
        assert getattr(NotificationConfig(**{name: n}), name) == n
    for n in (low - 1, high + 1):
        with pytest.raises(ValidationError):
            NotificationConfig(**{name: n})
