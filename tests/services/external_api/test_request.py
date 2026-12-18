from unittest.mock import Mock

import httpx
import pytest

from app.integrations.external.errors import ExternalAPIError
from app.services.external_api.models import ExternalAPIRequest
from app.services.repository.bootstrap import create_external_api_service
from tests.services.notification.test_config import settings


def test_bootstrap(config):
    assert create_external_api_service(settings()) is None
    handler = Mock(return_value=httpx.Response(200, json={"value": "ok"}))
    service = create_external_api_service(
        settings(external_api=config), transport=httpx.MockTransport(handler)
    )
    assert service.request(ExternalAPIRequest(operation="read")).data == {"value": "ok"}
    handler.assert_called_once()


@pytest.mark.parametrize(
    ("code", "kwargs"),
    [
        ("read", {"params": {"x": "unknown"}}),
        ("read", {"params": {"q": "🌷" * 257}}),
        ("read", {"json_body": {}}),
        ("read", {"params": {"q": 1}}),
        ("read", {"idempotency_key": "\\n\n"}),
        ("write", {"json_body": {"value": "x" * 262144}}),
        ("write", {"json_body": {"value": float("nan")}}),
        ("read", {"method": "POST"}),
        ("read", {"path": "/other"}),
        ("bad", {}),
    ],
)
def test_reject_before_network(config, code, kwargs):
    handler = Mock()
    service = create_external_api_service(
        settings(external_api=config), transport=httpx.MockTransport(handler)
    )
    with pytest.raises((ValueError, ExternalAPIError)):
        service.request(ExternalAPIRequest(operation=code, **kwargs))
    handler.assert_not_called()
