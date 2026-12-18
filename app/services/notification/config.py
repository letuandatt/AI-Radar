"""Delivery policy, independent of the email credential source."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ChannelName = Literal["log", "email", "zalo"]


class NotificationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    enabled_channels: list[ChannelName] = Field(
        default_factory=lambda: list[ChannelName](["log"]), strict=True
    )
    max_attempts: int = Field(default=3, ge=1, le=10)
    retry_backoff_seconds: int = Field(default=2, ge=0, le=60)
    history_limit: int = Field(default=100, ge=1, le=500)

    @field_validator("enabled_channels")
    @classmethod
    def unique(cls, channels: list[ChannelName]) -> list[ChannelName]:
        if len(set(channels)) != len(channels):
            raise ValueError("Duplicate notification channel")
        return channels
