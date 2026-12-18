from unittest.mock import Mock

import pytest

from app.services.notification.channels import dispatch
from app.services.notification.models import ChannelResult, NotificationMessage


@pytest.mark.parametrize(
    ("response", "status", "retry"),
    [
        (ChannelResult(status="accepted", provider_message_id="r"), "accepted", False),
        (ChannelResult(status="accepted"), "unknown", False),
        (ChannelResult(status="failed", error_code="denied"), "failed", False),
        (
            ChannelResult(status="failed", retryable=True, error_code="connect_timeout"),
            "failed",
            True,
        ),
        (TimeoutError("private"), "unknown", False),
    ],
)
def test_one_dispatch(response, status, retry):
    adapter = Mock()
    adapter.name = "email"
    adapter.send.side_effect = [response]
    message = NotificationMessage(kind="system", subject="s", markdown="m")
    result = dispatch(adapter, message, "dest")
    assert (result.status, result.retryable) == (status, retry)
    assert "private" not in str(result)
    adapter.send.assert_called_once_with(message, "dest")
