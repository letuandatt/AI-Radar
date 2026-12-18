import pytest

from app.integrations.zalo.credentials import ZaloCredentials
from app.integrations.zalo.webhook import EventError, authenticate, verify_webhook_signature
from tests.services.notification.test_config import settings

RAW = (
    '{"app_id": "01", "recipient":{"id":"02"}, "timestamp":"1800000000000", "text":"Chào 🌷"}'
).encode()
MAC = "mac=2ccb5ff5de23a4bebfa30f24458ba6483e0a94060b09c0738656dbfb722fd631"


def credentials():
    return ZaloCredentials.from_settings(
        settings(
            _env_file=None,
            zalo_app_id="01",
            zalo_owner_id="03",
            zalo_oa_id="02",
            zalo_recipient_id="04",
            zalo_access_token="fake-token",
            zalo_webhook_secret="fake-oa",
            zalo_id_hash_key="independent",
        )
    )


def test_raw_fixture():
    params = dict(app_id="01", timestamp="1800000000000", oa_secret="fake-oa")
    assert verify_webhook_signature(RAW, MAC, **params)
    for other in (RAW + b" ", RAW.replace(b": ", b":"), RAW.replace(b"02", b"04")):
        assert not verify_webhook_signature(other, MAC, **params)
    assert authenticate(RAW, [MAC], credentials(), now_ms=1800000000000)["text"] == "Chào 🌷"
    assert not verify_webhook_signature(RAW, MAC, **(params | {"oa_secret": ""}))


@pytest.mark.parametrize(
    "signatures", [[], [MAC, MAC], [MAC + " "], [MAC[4:]], ["mac=" + "0" * 64]]
)
def test_single_mac(signatures):
    with pytest.raises(EventError) as error:
        authenticate(RAW, signatures, credentials(), now_ms=1800000000000)
    assert error.value.status == 401
