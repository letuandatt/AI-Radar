from dataclasses import replace

import httpx
import pytest

from app.integrations.external.errors import ExternalAPIError
from app.services.external_api.models import ExternalAPIRequest, ExternalAPIResult
from tests.services.external_api.test_request_lifecycle import ok, runtime
from tests.services.external_api.test_response import Data, Page


def test_roundtrip(config, contracts):
    contracts["read"] = replace(contracts["read"], response=Page)
    svc, handler, _ = runtime(config, [ok(), httpx.Response(200, json=[{"value": "ok"}])])
    request = ExternalAPIRequest(operation="read")
    raw = svc.request(request)
    typed = svc.request_validated(request, Page)
    for result, model in [(raw, type(raw)), (typed, ExternalAPIResult[Page])]:
        assert result.model_dump().keys() == {
            "status_code",
            "data",
            "attempts",
            "latency_ms",
            "request_id",
        }
        assert model.model_validate_json(result.model_dump_json()) == result
    assert typed.data.root == [Data(value="ok")] and handler.call_count == 2


@pytest.mark.parametrize(
    "data", [[{"value": "ok"}] * 3, [{"value": 1}], [{"value": "ok", "extra": "bad"}], {}]
)
def test_bounded_page(config, contracts, data):
    contracts["read"] = replace(contracts["read"], response=Page)
    svc, handler, _ = runtime(config, [httpx.Response(200, json=data)])
    with pytest.raises(ExternalAPIError, match="invalid_response"):
        svc.request_json(ExternalAPIRequest(operation="read"), Page)
    handler.assert_called_once()


@pytest.mark.parametrize(
    "body", [b"null", b"", b"{", b"{}", b'{"value":5}', b'{"value":"secret","extra":5}', b"[]"]
)
def test_reject_once(config, body, caplog):
    svc, handler, _ = runtime(
        config, [httpx.Response(201, headers={"content-type": "application/json"}, content=body)]
    )
    with caplog.at_level("INFO"), pytest.raises(ExternalAPIError) as err:
        svc.request_json(
            ExternalAPIRequest(
                operation="safe", json_body={"value": "secret"}, idempotency_key="test"
            ),
            Data,
        )
    e = err.value
    assert e.code == "invalid_response" and e.unknown and e.request_id and e.attempts == 1
    assert e.status_code == 201 and not e.retryable and e.__context__ is None
    assert "secret" not in caplog.text and caplog.text.count("error_code=invalid_response") == 1
    handler.assert_called_once()


def test_no_content(config):
    svc, handler, _ = runtime(config, [httpx.Response(204), httpx.Response(204)])
    empty = ExternalAPIRequest(operation="empty")
    assert svc.request(empty).data is None
    with pytest.raises(ExternalAPIError):
        svc.request_json(empty, Data)
    with pytest.raises(ExternalAPIError, match="invalid_response"):
        svc.request_json(ExternalAPIRequest(operation="read"), Data)
    assert handler.call_count == 2


@pytest.mark.parametrize("status", [301, 307, 403])
def test_uncertainty_survives_retry(config, status):
    svc, handler, _ = runtime(
        config,
        [
            httpx.Response(503),
            httpx.Response(status, headers={"location": "https://other.invalid"}),
        ],
    )
    with pytest.raises(ExternalAPIError) as err:
        svc.request_json(
            ExternalAPIRequest(operation="safe", json_body={"value": "ok"}, idempotency_key="test"),
            Data,
        )
    assert err.value.unknown and err.value.status_code == status and handler.call_count == 2
