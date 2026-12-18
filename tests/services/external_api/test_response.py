from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import Annotated
from unittest.mock import Mock

import httpx
import pytest
from pydantic import Field, RootModel

from app.integrations.external.client import ExternalAPIClient
from app.integrations.external.errors import ExternalAPIError
from app.services.external_api.models import ExternalAPIRequest
from app.services.external_api.service import ExternalAPIService
from tests.integrations.external.conftest import Data, Params


class Page(RootModel[Annotated[list[Data], Field(max_length=2)]]):
    pass


def make_service(config, handler):
    return ExternalAPIService(ExternalAPIClient(config, transport=httpx.MockTransport(handler)))


def test_no_replay(config):
    handler = Mock(return_value=httpx.Response(200, json={"value": "ok"}))
    service = make_service(config, handler)
    request = ExternalAPIRequest(operation="read")
    with pytest.raises(ExternalAPIError):
        service.request_validated(request, Params)
    handler.assert_not_called()
    assert service.request_json(request, Data) == Data(value="ok")
    handler.assert_called_once()


def test_interleaving(config):
    barrier = Barrier(2)

    def handle(req):
        barrier.wait(timeout=5)
        return httpx.Response(int(req.url.params["q"]), json={"value": req.headers["x-request-id"]})

    service = make_service(config, handle)

    def call(status):
        return service.request_validated(
            ExternalAPIRequest(operation="read", params={"q": str(status)}), Data
        )

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(call, [200, 201])
    assert a.request_id != b.request_id
    assert (a.status_code, b.status_code) == (200, 201)
    for r in [a, b]:
        assert r.data.value == r.request_id and r.attempts == 1 and r.latency_ms >= 0
