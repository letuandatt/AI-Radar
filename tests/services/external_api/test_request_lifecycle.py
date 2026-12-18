from email.utils import formatdate
from time import time
from unittest.mock import Mock

import httpx
import pytest

from app.core.run_metrics import RunMetrics
from app.integrations.external.client import ExternalAPIClient
from app.integrations.external.errors import ExternalAPIError
from app.services.external_api.models import ExternalAPIRequest
from app.services.external_api.service import ExternalAPIService


class Clock:
    now = 100

    def __init__(self):
        self.waits = []

    def pause(self, seconds):
        self.waits.append(seconds)
        self.now += seconds


def runtime(config, results):
    clock = Clock()
    handler = Mock(side_effect=results)
    client = ExternalAPIClient(
        config, transport=httpx.MockTransport(handler), clock=lambda: clock.now, pause=clock.pause
    )
    return ExternalAPIService(client, metrics=RunMetrics.start("external")), handler, clock


def ok():
    return httpx.Response(200, json={"value": "yes"})


@pytest.mark.parametrize(
    "failure",
    [httpx.Response(s) for s in (429, 500, 502, 503, 504)]
    + [httpx.ReadTimeout("private"), httpx.ConnectError("private")],
)
def test_get_retry(failure, config):
    svc, handler, clock = runtime(
        config, [failure, httpx.Response(429, headers={"Retry-After": "5"}), ok()]
    )
    result = svc.request(ExternalAPIRequest(operation="read"))
    assert result.attempts == 3 and clock.waits == [1, 5] and result.latency_ms == 6000
    assert {c.args[0].headers["x-request-id"] for c in handler.call_args_list} == {
        result.request_id
    }
    assert svc.metrics.metrics == dict(
        external_api_requests=1, external_api_attempts=3, external_api_errors=0
    )


@pytest.mark.parametrize(
    ("operation", "key", "response", "unknown"),
    [
        ("write", "key", httpx.Response(503), True),
        ("write", "key", httpx.Response(429), False),
        ("write", None, httpx.ConnectTimeout("x"), False),
        ("safe", None, httpx.Response(500), True),
        ("safe", "key", httpx.ReadTimeout("x"), True),
        ("safe", "key", httpx.Response(201, json=None), True),
        ("safe", "key", httpx.Response(403), False),
    ],
)
def test_post_does_not_repeat(config, operation, key, response, unknown):
    svc, handler, clock = runtime(config, [response, ok()])
    with pytest.raises(ExternalAPIError) as error:
        svc.request(
            ExternalAPIRequest(operation=operation, json_body={"value": "x"}, idempotency_key=key)
        )
    assert error.value.unknown is unknown and not error.value.retryable
    if operation == "write":
        assert "idempotency-key" not in handler.call_args.args[0].headers
    assert handler.call_count == 1 and not clock.waits


def test_documented_replay(config):
    svc, handler, clock = runtime(config, [httpx.Response(503), ok()])
    result = svc.request(
        ExternalAPIRequest(operation="safe", json_body={"value": "x"}, idempotency_key="job-1")
    )
    assert result.attempts == 2 and clock.waits == [1]
    for call in handler.call_args_list:
        assert call.args[0].headers["idempotency-key"] == "job-1"
        assert call.args[0].headers["x-request-id"] == result.request_id


@pytest.mark.parametrize("after", ["20", "40", formatdate(time() + 3600, usegmt=True)])
def test_do_not_send_early(config, after):
    svc, handler, clock = runtime(config, [httpx.Response(429, headers={"Retry-After": after})])
    with pytest.raises(ExternalAPIError) as error:
        svc.request(ExternalAPIRequest(operation="read"))
    assert error.value.code == "retry_deferred" and handler.call_count == 1 and not clock.waits


def test_no_nested_retry(config):
    svc, handler, clock = runtime(config, [httpx.Response(503) for _ in range(4)])
    with pytest.raises(ExternalAPIError) as error:
        svc.request(ExternalAPIRequest(operation="read"))
    assert error.value.attempts == handler.call_count == 3 and clock.waits == [1, 2]
    assert svc.metrics.metrics == dict(
        external_api_requests=1, external_api_attempts=3, external_api_errors=1
    )
