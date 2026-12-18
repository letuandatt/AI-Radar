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
