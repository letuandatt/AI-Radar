"""Fake OA credentials and an independent signer for simulated deliveries."""

import hashlib
import json

from app.config.settings import Settings

NOW = 1800000000000


def configured(**changes):
    return Settings(
        **(
            dict(
                _env_file=None,
                cohere_api_key="",
                qdrant_url="http://localhost:6333",
                qdrant_api_key="",
                zalo_app_id="01",
                zalo_oa_id="02",
                zalo_owner_id="03",
                zalo_recipient_id="04",
                zalo_access_token="fake-token",
                zalo_webhook_secret="fake-oa",
                zalo_id_hash_key="independent",
                zalo_webhook_enabled=True,
            )
            | changes
        )
    )


def signed(msg_id="one", text="Xin chào 🌷", **changes):
    obj = (
        dict(
            app_id="01",
            timestamp=str(NOW),
            sender={"id": "03"},
            recipient={"id": "02"},
            message={"msg_id": msg_id, "text": text},
            event_name="user_send_text",
        )
        | changes
    )
    data = json.dumps(obj, ensure_ascii=False)
    mac = hashlib.sha256(("01" + data + str(obj["timestamp"]) + "fake-oa").encode()).hexdigest()
    return data.encode(), ["mac=" + mac]


def webhook(path, *, chat=None, post=None, clock=lambda: NOW / 1000, **kwargs):
    from unittest.mock import Mock

    import httpx

    from app.integrations.zalo.credentials import ZaloCredentials
    from app.integrations.zalo.handler import ZaloWebhookHandler
    from app.integrations.zalo.zalo_client import ZaloOAClient
    from app.services.qa import ChatResponse
    from app.storage.knowledge.notification_store import NotificationStatusStore
    from app.storage.knowledge.zalo_store import ZaloEventStore

    path.touch(exist_ok=True)
    config = configured(sqlite_path=path, **kwargs)
    if chat is None:
        chat = Mock()
        chat.ask.return_value = ChatResponse(
            conversation_id="fake", grounded=False, answer="", confidence=0
        )
    if post is None:
        post = Mock(
            side_effect=lambda request: httpx.Response(
                200, json={"error": 0, "data": {"message_id": "receipt", "user_id": "03"}}
            )
        )
    client = ZaloOAClient(
        ZaloCredentials.from_settings(config), transport=httpx.MockTransport(post)
    )
    service = ZaloWebhookHandler(
        config, chat, ZaloEventStore(path, clock=clock), NotificationStatusStore(path), client
    )
    return service, post
