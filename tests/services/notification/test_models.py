from unittest.mock import patch

import pytest
from pydantic import ValidationError

from app.pipelines.daily_digest import LogChannel
from app.services.notification.channels import LogNotificationChannel
from app.services.notification.models import ChannelResult, NotificationMessage


@pytest.mark.parametrize(
    "bad",
    [
        dict(kind="digest"),
        dict(subject=" \t"),
        dict(subject="x\r\n"),
        dict(subject="x" * 201),
        dict(markdown="x" * 100001),
        dict(html=" "),
        dict(metadata={"token": "x"}),
        dict(notification_id="a@b.com"),
        dict(other="x"),
    ],
)
def test_invalid_envelopes(bad):
    with pytest.raises(ValidationError):
        NotificationMessage.model_validate(dict(kind="alert", subject="s", markdown="m") | bad)


def test_local_log():
    message = NotificationMessage(subject="s" * 200, kind="system", markdown="x" * 100000)
    with patch("app.services.notification.channels.logger") as logger:
        assert LogChannel().send("private")
        assert LogNotificationChannel().send(message, "recipient").status == "accepted"
        assert logger.info.call_count == 2
        for secret in ("private", "recipient", "x" * 10, "s" * 10):
            assert secret not in str(logger.mock_calls)


@pytest.mark.parametrize(
    "invalid",
    [
        dict(status="sending"),
        dict(status="unknown", retryable=True),
        dict(status="accepted", provider_message_id=" "),
    ],
)
def test_invalid_outcome(invalid):
    with pytest.raises(ValidationError):
        ChannelResult(**invalid)
