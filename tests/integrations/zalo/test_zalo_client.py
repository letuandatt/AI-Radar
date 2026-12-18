import json

import httpx
import pytest

from app.integrations.zalo.zalo_client import ZaloOAClient, ZaloSendError

from .test_zalo_signature import credentials


def test_one_message_and_separate_probe():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(
            200, json={"error": 0, "data": {"message_id": "abc", "user_id": "03", "oa_id": "02"}}
        )

    client = ZaloOAClient(credentials(), transport=httpx.MockTransport(handle))
    assert client.send_text("03", "Xin chào 🌷", idempotency_key="local") == "abc"
    assert client.health()
    post, get = requests
    assert post.method == "POST" and str(post.url) == "https://openapi.zalo.me/v3.0/oa/message/cs"
    assert post.headers["access_token"] == "fake-token"
    assert post.headers["content-type"] == "application/json"
    assert json.loads(post.content) == {
        "recipient": {"user_id": "03"},
        "message": {"text": "Xin chào 🌷"},
    }
    assert "local" not in str(post.headers)
    assert get.method == "GET" and str(get.url) == "https://openapi.zalo.me/v2.0/oa/getoa"
    assert set(get.extensions["timeout"].values()) == {3}
    assert set(post.extensions["timeout"].values()) == {20}


@pytest.mark.parametrize("uid,text", [(" ", "hey"), ("03", " "), ("03", "x" * 2001)])
def test_invalid_locally(uid, text):
    calls = []
    client = ZaloOAClient(credentials(), transport=httpx.MockTransport(calls.append))
    with pytest.raises(ZaloSendError):
        client.send_text(uid, text)
    assert not calls


def test_redacted_credentials():
    cred = credentials()
    assert "fake" not in repr(cred)
    assert cred.reference("event", "03") != cred.reference("uid", "03")
