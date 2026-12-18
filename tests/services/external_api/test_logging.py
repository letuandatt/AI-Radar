import httpx
import pytest

from app.integrations.external.errors import ExternalAPIError
from app.services.external_api.models import ExternalAPIRequest

from .test_request_lifecycle import runtime


def test_safe_completion_log(config, caplog):
    caplog.set_level("DEBUG")
    svc, handler, clock = runtime(
        config,
        [
            httpx.ReadTimeout("private-error"),
            httpx.Response(200, json={"value": "private-response"}),
            httpx.RemoteProtocolError("private-error"),
        ],
    )
    request = ExternalAPIRequest(operation="read", params={"q": "private-param"})
    response = svc.request(request)
    with pytest.raises(ExternalAPIError) as error:
        svc.request(
            ExternalAPIRequest(
                operation="write",
                json_body={"value": "private-body"},
                idempotency_key="private-header",
            )
        )
    assert error.value.unknown
    output = (
        caplog.text + str(error.value) + repr(svc.metrics.metrics) + repr(request) + repr(response)
    )
    assert "private-" not in output and "dummy-token" not in output
    assert caplog.text.count("external request_id=") == 2
    assert response.request_id in caplog.text and error.value.request_id in caplog.text
