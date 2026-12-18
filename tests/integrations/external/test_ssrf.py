from dataclasses import replace
from unittest.mock import Mock

import httpx
import pytest

from app.config.settings import Settings
from app.integrations.external.client import ExternalAPIClient
from app.integrations.external.config import ExternalAPIConfig
from app.integrations.external.errors import ExternalAPIError

from .conftest import HOST


@pytest.mark.parametrize(
    "origin",
    [
        "http://partner.example.org",
        "https://127.0.0.1",
        "https://169.254.169.254",
        "https://[::1]",
        "https://api.internal",
        "https://metadata.google.internal",
        "https://partner.example.org:444",
        "https://partner.example.org/foo",
        "https://partner.example.org?",
        "https://partner.example.org#",
        "https://user@partner.example.org",
        "https://partner.example.org\n",
    ],
)
def test_invalid_origin(contracts, origin):
    with pytest.raises(ValueError) as exc:
        ExternalAPIConfig(
            enabled=True,
            allowed_hosts=[HOST],
            base_url=origin,
            allowed_operations=["read"],
            auth_token="secret-marker",
        )
    assert "secret-marker" not in str(exc.value)


@pytest.mark.parametrize(
    "field,value",
    [
        *(
            ("path", p)
            for p in (
                "//evil",
                "/a/..",
                "/x%2f",
                "/x\\y",
                "/x?",
                "/a#",
                "http://other",
                "/a//b",
                "/x\r",
            )
        ),
        ("method", "PUT"),
        ("host", "other.example.org"),
        ("auth", "X-Header"),
    ],
)
def test_operation_rechecked_at_call(config, contracts, field, value):
    contracts["read"] = replace(contracts["read"], **{field: value})
    handler = Mock()
    with pytest.raises(ExternalAPIError):
        ExternalAPIClient(config, transport=httpx.MockTransport(handler)).request("read")
    handler.assert_not_called()


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "::1",
        "10.0.0.1",
        "169.254.169.254",
        "fc00::1",
        "192.168.1.1",
        "224.0.0.1",
        "localhost",
    ],
)
def test_connect_target_must_be_public(config, contracts, address, monkeypatch):
    transport = Mock()
    monkeypatch.setattr(httpx, "AsyncHTTPTransport", transport)
    contracts["read"] = replace(contracts["read"], address=address)
    with pytest.raises(ExternalAPIError):
        ExternalAPIClient(config).request("read")
    transport.assert_not_called()


def test_pinned_connection_never_resolves_again(config, contracts, monkeypatch):
    import socket

    resolver = Mock(side_effect=AssertionError)
    monkeypatch.setattr(socket, "getaddrinfo", resolver)
    contracts["read"] = replace(contracts["read"], address="8.8.8.8")
    handler = Mock(return_value=httpx.Response(200, json={"value": "ok"}))
    transport = Mock(return_value=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "AsyncHTTPTransport", transport)
    ExternalAPIClient(config).request("read")
    transport.assert_called_once_with(verify=True, trust_env=False, retries=0)
    request = handler.call_args.args[0]
    assert request.url.host == "8.8.8.8"
    assert request.headers["host"] == request.extensions["sni_hostname"] == HOST
    resolver.assert_not_called()


def test_settings(contracts, tmp_path, monkeypatch):
    keys = dict(cohere_api_key="", qdrant_url="", qdrant_api_key="")
    monkeypatch.chdir(tmp_path)
    assert not Settings(**keys).external_api.enabled
    monkeypatch.setenv("EXTERNAL_API_ENABLED", "true")
    with pytest.raises(ValueError):
        Settings(**keys)
    (tmp_path / ".env").write_text(
        "EXTERNAL_API_BASE_URL=https://partner.example.org\n"
        'EXTERNAL_API_AUTH_TOKEN=private-123\nEXTERNAL_API_ALLOWED_HOSTS=["Partner.example.org"]\n'
        'EXTERNAL_API_ALLOWED_OPERATIONS=["read"]\nEXTERNAL_API_TIMEOUT=4\n'
    )
    cfg = Settings(**keys)
    assert cfg.external_api.timeout == 4 and "private-123" not in repr(cfg)
    monkeypatch.setenv("EXTERNAL_API_TIMEOUT", "3")
    assert Settings(**keys).external_api.timeout == 3
    monkeypatch.setenv("EXTERNAL_API_ALLOWED_OPERATIONS", '["undocumented"]')
    with pytest.raises(ValueError):
        Settings(**keys)
