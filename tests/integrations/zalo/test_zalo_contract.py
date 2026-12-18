from unittest.mock import Mock

import httpx
import pytest

from app.integrations.zalo.webhook import EventError, authenticate
from app.integrations.zalo.zalo_client import ZaloOAClient
from tests.fakes.zalo import NOW, signed

from .test_zalo_signature import credentials


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({"app_id": "11"}, 403),
        ({"recipient": {"id": "1"}}, 403),
        ({"timestamp": str(NOW - 300001)}, 401),
        ({"timestamp": str(NOW + 300001)}, 401),
        ({"timestamp": NOW}, 400),
        ({"app_id": 1}, 400),
    ],
)
def test_envelope(changes, status):
    with pytest.raises(EventError) as err:
        authenticate(*signed(**changes), credentials(), now_ms=NOW)
    assert err.value.status == status


@pytest.mark.parametrize(
    "bad", [b'{"k":1,"k":2}', b'{"timestamp":NaN}', b"[]", b"\xff", b"x" * 65537]
)
def test_invalid_body(bad):
    with pytest.raises(EventError) as err:
        authenticate(bad, ["invalid"], credentials(), now_ms=NOW)
    assert err.value.status == (413 if len(bad) > 65536 else 400)


@pytest.mark.parametrize(
    "result",
    [
        httpx.Response(200, json={"error": 0, "data": {"oa_id": "1"}}),
        httpx.Response(200, json={"error": -216}),
        httpx.Response(401),
        httpx.ReadTimeout("x"),
    ],
)
def test_probe_failure(result):
    handler = Mock(side_effect=[result])
    assert not ZaloOAClient(credentials(), transport=httpx.MockTransport(handler)).health()
    handler.assert_called_once()
    assert handler.call_args.args[0].method == "GET"
