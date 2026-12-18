"""Immutable, redacted credentials shared by both independent OA paths."""

import hmac
import json
from dataclasses import dataclass
from typing import Literal

from pydantic import SecretStr

from app.config.settings import Settings


def valid_id(value: object) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 64 and value.isascii() and value.isdecimal()


@dataclass(frozen=True, repr=False)
class ZaloCredentials:
    app_id: str
    oa_id: str
    owner_id: str
    recipient_id: str
    access_token: SecretStr
    oa_secret: SecretStr
    hash_key: SecretStr
    app_secret: SecretStr

    @classmethod
    def from_settings(cls, settings: Settings) -> "ZaloCredentials":
        return cls(
            settings.zalo_app_id,
            settings.zalo_oa_id,
            settings.zalo_owner_id,
            settings.zalo_recipient_id,
            SecretStr(settings.zalo_access_token),
            SecretStr(settings.zalo_webhook_secret),
            settings.zalo_id_hash_key,
            SecretStr(settings.zalo_app_secret),
        )

    @property
    def ready(self) -> bool:
        key = self.hash_key.get_secret_value()
        return (
            valid_id(self.app_id)
            and valid_id(self.oa_id)
            and bool(self.access_token.get_secret_value().strip())
            and bool(key.strip())
            and self.hash_key not in (self.access_token, self.oa_secret, self.app_secret)
        )

    @property
    def webhook_ready(self) -> bool:
        return (
            self.ready
            and valid_id(self.owner_id)
            and bool(self.oa_secret.get_secret_value().strip())
            and self.oa_secret not in (self.app_secret, self.access_token)
        )

    def reference(self, domain: Literal["uid", "event"], value: str) -> str:
        if not self.ready:
            raise ValueError("Missing OA configuration")
        data = json.dumps(
            ["ai-radar", self.app_id, self.oa_id, domain, value], separators=(",", ":")
        )
        return hmac.digest(self.hash_key.get_secret_value().encode(), data.encode(), "sha256").hex()
