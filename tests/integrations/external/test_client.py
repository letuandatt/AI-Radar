from unittest.mock import Mock

import httpx
import pytest

from app.integrations.external.client import ExternalAPIClient
from app.integrations.external.config import ExternalAPIConfig
from app.integrations.external.errors import ExternalAPIDisabledError, ExternalAPIError


def test_read(config):
    handler = Mock(return_value=httpx.Response(200, json={"value": "ok"}))
    result = ExternalAPIClient(config, transport=httpx.MockTransport(handler)).request(
        "read", params={"q": "a & b"}
    )
    req = handler.call_args.args[0]
    assert str(req.url) == "https://partner.example.org/private-read?q=a+%26+b"
    assert req.headers["Authorization"] == "Bearer dummy-token"
    assert req.headers["x-request-id"] == result.request_id
    assert result.data == {"value": "ok"} and result.attempts == 1


def test_disabled_unknown_and_unpinned(config):
    with pytest.raises(ExternalAPIDisabledError):
        ExternalAPIClient(ExternalAPIConfig()).request("read")
    for code in ("other", "read"):
        with pytest.raises(ExternalAPIError) as err:
            ExternalAPIClient(config).request(code)
        assert err.value.attempts == 0
