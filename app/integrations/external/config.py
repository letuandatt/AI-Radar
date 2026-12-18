"""Explicit external API settings, loaded from the application's shared sources."""

import re
from typing import Any, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from . import operations


def host_name(host: str) -> str:
    name = host.lower()
    if (
        len(name) > 253
        or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", name)
        or name.endswith((".local", ".localhost", ".internal", ".lan", ".home", ".arpa"))
        or name.startswith(("metadata.", "localhost."))
    ):
        raise ValueError("Invalid external host")
    return name


class ExternalAPIConfig(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", hide_input_in_errors=True, allow_inf_nan=False
    )
    enabled: bool = False
    base_url: str = Field(default="", repr=False)
    allowed_hosts: tuple[str, ...] = Field(default=(), max_length=20)
    allowed_operations: tuple[str, ...] = ()
    auth_token: SecretStr = Field(default=SecretStr(""), repr=False, exclude=True)
    timeout: float = Field(default=20, gt=0, le=120)
    max_attempts: int = Field(default=3, ge=1, le=5)
    max_response_bytes: int = Field(default=1_000_000, ge=1024, le=5_000_000)

    @field_validator("allowed_hosts")
    @classmethod
    def hosts(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(host_name(v) for v in values)

    @property
    def host(self) -> str:
        return urlsplit(self.base_url).hostname or ""

    @model_validator(mode="after")
    def validate_contracts(self) -> Self:
        if not self.enabled:
            return self
        if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::443)?/?", self.base_url):
            raise ValueError("Expected an approved HTTPS origin")
        if host_name(self.host) not in self.allowed_hosts or not self.allowed_operations:
            raise ValueError("Missing operation or host approval")
        for code in self.allowed_operations:
            self.operation(code)
        return self

    def operation(self, code: str) -> operations.Operation:
        if (
            not self.enabled
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", code)
            or code not in self.allowed_operations
        ):
            raise ValueError("Operation disabled")
        spec = operations.OPERATIONS.get(code)
        if not spec or self.host != spec.host or self.host not in self.allowed_hosts:
            raise ValueError("Operation unavailable")
        spec.check()
        if spec.auth == "bearer" and not re.fullmatch(
            r"[!-~]+", self.auth_token.get_secret_value()
        ):
            raise ValueError("Invalid external credentials")
        return spec


def external_settings(values: Any) -> Any:
    if not isinstance(values, dict):
        return values
    data = values.copy()
    flat = {
        name: data.pop("external_api_" + name)
        for name in ExternalAPIConfig.model_fields
        if "external_api_" + name in data
    }
    if flat and "external_api" not in data:
        data["external_api"] = flat
    return data
