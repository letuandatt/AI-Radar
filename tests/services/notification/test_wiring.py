from unittest.mock import Mock

import pytest

from app.services.notification.channels import UnconfiguredChannel
from app.services.notification.models import NotificationMessage
from app.services.repository.bootstrap import create_notification_channels

from .test_config import settings


@pytest.fixture
def email_env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name, value in {
        "EMAIL_SENDER_EMAIL": "sender@example.com",
        "EMAIL_PUBLIC_BASE_URL": "https://news.example.org",
        "EMAIL_WEBHOOK_SECRET": "s" * 32,
        "EMAIL_BREVO_API_KEY": "private",
        "WEB_ENABLED": "true",
        "WEB_EMAIL_CALLBACKS_ENABLED": "true",
        "WEB_ALLOWED_HOSTS": '["news.example.org"]',
        "NOTIFICATION_ENABLED_CHANNELS": '["email"]',
    }.items():
        monkeypatch.setenv(name, value)


def test_disabled_and_email_only(email_env, monkeypatch):
    factory = Mock()
    monkeypatch.setenv("NOTIFICATION_ENABLED_CHANNELS", '["log"]')
    assert list(create_notification_channels(settings(), email_factory=factory)) == ["log"]
    factory.assert_not_called()
    monkeypatch.setenv("NOTIFICATION_ENABLED_CHANNELS", '["email"]')
    assert create_notification_channels(settings(), email_factory=factory) == {
        "email": factory.return_value
    }
    factory.assert_called_once()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("EMAIL_BREVO_API_KEY", ""),
        ("EMAIL_SENDER_EMAIL", "bad"),
        ("EMAIL_WEBHOOK_SECRET", " "),
        ("EMAIL_PUBLIC_BASE_URL", "https://news.example.org/path"),
        ("EMAIL_PUBLIC_BASE_URL", "https://news.example.org?q=private"),
        ("EMAIL_PUBLIC_BASE_URL", "http://news.example.org"),
        ("EMAIL_PUBLIC_BASE_URL", "https://127.0.0.1"),
        ("WEB_ENABLED", "false"),
        ("WEB_EMAIL_CALLBACKS_ENABLED", "false"),
        ("WEB_ALLOWED_HOSTS", '["localhost"]'),
    ],
)
def test_isolation(email_env, monkeypatch, name, value, caplog):
    monkeypatch.setenv(name, value)
    monkeypatch.setenv("NOTIFICATION_ENABLED_CHANNELS", '["email","zalo","log"]')
    factory = Mock()
    channels = create_notification_channels(settings(), email_factory=factory)
    message = NotificationMessage(kind="system", subject="s", markdown="private")
    assert channels["log"].send(message, "log").status == "accepted"
    for key in ("email", "zalo"):
        assert isinstance(channels[key], UnconfiguredChannel)
        assert channels[key].send(message, "").status == "not_configured"
    assert "private" not in caplog.text
    factory.assert_not_called()
