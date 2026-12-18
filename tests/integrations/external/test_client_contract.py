from unittest.mock import Mock

import httpx
import pytest

from app.integrations.external.client import ExternalAPIClient
from app.integrations.external.errors import ExternalAPIError


class Stream(httpx.AsyncByteStream):
    closed = False

    async def __aiter__(self):
        yield b"x" * 600
        yield b"z" * 600
        raise AssertionError("must stop reading")

    async def aclose(self):
        self.closed = True


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(301, headers={"location": "https://other.example.org"}),
        httpx.Response(200, json={"value": "ok"}, headers={"content-type": "text/html"}),
        httpx.Response(200, headers={"content-length": "10000000000"}),
        httpx.Response(200, stream=Stream(), headers={"content-encoding": "br"}),
        httpx.Response(200, stream=Stream(), headers={"content-type": "application/json"}),
        httpx.Response(200, content=b"", headers={"content-type": "application/json"}),
        httpx.Response(204),
    ],
)
def test_invalid_responses_are_closed(config, response):
    handler = Mock(return_value=response)
    client = ExternalAPIClient(
        config.model_copy(update={"max_response_bytes": 1024}),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ExternalAPIError) as err:
        client.request("read")
    assert err.value.attempts == 1 and response.is_closed
    handler.assert_called_once()


def test_created_and_empty(config):
    handler = Mock(side_effect=[httpx.Response(201, json={"value": "ok"}), httpx.Response(204)])
    client = ExternalAPIClient(config, transport=httpx.MockTransport(handler))
    assert client.request("write", json_body={"value": "x"}).status_code == 201
    assert client.request("empty").data is None
    assert "authorization" not in handler.call_args.args[0].headers
