from unittest.mock import Mock

import httpx
import pytest

from app.integrations.zalo.zalo_client import ZaloOAClient, ZaloSendError

from .test_zalo_signature import credentials


@pytest.mark.parametrize(
    ("response", "code", "retry", "unknown"),
    [
        *[
            (httpx.Response(n), "authorization" if n in (401, 403) else "rejected", False, False)
            for n in (400, 401, 403, 422)
        ],
        *[
            (
                httpx.Response(200, json={"error": n, "message": "private"}),
                "authorization",
                False,
                False,
            )
            for n in (-216, -220, -223)
        ],
        (httpx.Response(200, json={"error": -211}), "rejected", False, False),
        (httpx.Response(429, headers={"Retry-After": "123"}), "rate_limited", True, False),
        (httpx.ConnectTimeout("private"), "connect", True, False),
        (httpx.ConnectError("private"), "connect", True, False),
        (httpx.WriteTimeout("private"), "unconfirmed", False, True),
        (httpx.ReadTimeout("private"), "unconfirmed", False, True),
        (httpx.Response(502), "unconfirmed", False, True),
        (
            httpx.Response(307, headers={"location": "https://example.org"}),
            "unconfirmed",
            False,
            True,
        ),
        (httpx.Response(200, content=b"x" * 65537), "response_limit", False, True),
        (httpx.Response(200, content=b"{"), "unconfirmed", False, True),
        *[
            (
                httpx.Response(200, json={"error": n, "data": {"message_id": "m"}}),
                "unconfirmed",
                False,
                True,
            )
            for n in (False, 0.0, "0", -99999, None)
        ],
        *[
            (httpx.Response(200, json={"error": 0, "data": d}), "invalid_receipt", False, True)
            for d in (
                {},
                {"message_id": 123},
                {"message_id": " "},
                {"message_id": "m", "user_id": "wrong"},
            )
        ],
    ],
)
def test_filtered_errors(response, code, retry, unknown, caplog):
    caplog.set_level("DEBUG")
    handler = Mock(side_effect=[response])
    client = ZaloOAClient(credentials(), transport=httpx.MockTransport(handler))
    with pytest.raises(ZaloSendError) as exc:
        client.send_text("12345678", "private")
    err = exc.value
    assert (err.code, err.retryable, err.unknown) == (code, retry, unknown)
    if code == "rate_limited":
        assert err.retry_after_seconds == 123
    if code == "authorization":
        with pytest.raises(ZaloSendError):
            client.send_text("12345678", "private")
    handler.assert_called_once()
    for secret in ("private", "12345678", "fake-token"):
        assert secret not in str(err) + caplog.text
