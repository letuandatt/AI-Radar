import httpx
import pytest

from app.integrations.external.errors import ExternalAPIError
from tests.services.external_api.test_request_lifecycle import runtime
from tests.services.external_api.test_response import Data, ExternalAPIRequest


@pytest.mark.parametrize("mode", ["oversize", "slow", "ok"])
def test_chunk_accounting_and_close(config, mode):
    class Stream(httpx.AsyncByteStream):
        closed = False

        async def __aiter__(self):
            yield b'{"value":"'
            if mode == "slow":
                clock.now += 30
            if mode == "oversize":
                for _ in range(3):
                    yield b"x" * 512
            yield b'ok"}'

        async def aclose(self):
            self.closed = True

    stream = Stream()
    svc, handler, clock = runtime(
        config.model_copy(update={"max_response_bytes": 1024}),
        [httpx.Response(200, headers={"content-type": "application/json"}, stream=stream)],
    )
    request = ExternalAPIRequest(operation="write", json_body={"value": "x"})
    if mode == "ok":
        assert svc.request_json(request, Data).value == "ok"
    else:
        with pytest.raises(ExternalAPIError) as err:
            svc.request_json(request, Data)
        assert err.value.unknown and err.value.status_code == 200
    assert stream.closed and handler.call_count == 1
