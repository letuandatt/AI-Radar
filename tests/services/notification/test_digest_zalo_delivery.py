import json
from unittest.mock import Mock

import httpx

from .test_zalo_channel import build, grant


def test_digest_uses_one_approved_destination(mail):
    handler = Mock(
        side_effect=[
            httpx.Response(
                200, json={"error": 0, "data": {"message_id": "receipt", "user_id": "04"}}
            )
        ]
    )
    service = build(mail.path, handler, source=grant, zalo_webhook_enabled=False)
    (first,) = service.send(mail.message, recipients={"zalo": ["03", "04", "04"]})
    assert first.status == "accepted" and len(first.recipient) == 64
    assert service.send(mail.message)[0].reused
    handler.assert_called_once()
    payload = json.loads(handler.call_args.args[0].content)
    assert payload["recipient"] == {"user_id": "04"}
    assert len(payload["message"]["text"]) <= 1900
    assert service.store.get(first.delivery_id).digest_date == mail.digest.digest_date
