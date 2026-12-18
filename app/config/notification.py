"""Map flat settings after the environment and dotenv sources have been merged."""

import json
from typing import Any

from app.services.notification.config import NotificationConfig


def notification_settings(values: Any) -> Any:
    if not isinstance(values, dict):
        return values
    data = values.copy()
    flat = {
        name: data.pop("notification_" + name)
        for name in NotificationConfig.model_fields
        if "notification_" + name in data
    }
    if isinstance(flat.get("enabled_channels"), str):
        flat["enabled_channels"] = json.loads(flat["enabled_channels"])
    if flat and "notification" not in data:
        data["notification"] = flat
    return data
