"""Isolated process configuration. Never require acquisition credentials to read a snapshot."""

import re
from ipaddress import ip_address
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class MCPEnabled(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_prefix="MCP_",
        frozen=True,
        hide_input_in_errors=True,
    )
    enabled: bool = False


def local_origin(value: str) -> bool:
    u = urlsplit(value)
    if u.scheme not in ("http", "https") or not u.hostname or u.username is not None:
        return False
    host = u.hostname
    if host != "localhost" and not ip_address(host).is_loopback:
        return False
    address = f"[{host}]" if ":" in host else host
    return value == f"{u.scheme}://{address}" + (f":{u.port}" if u.port else "")


class MCPConfig(MCPEnabled):
    transport: Literal["stdio", "streamable-http"] = "stdio"
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1, le=65535)
    server_name: str = Field(default="ai-radar", pattern=r"^[a-zA-Z0-9._-]{1,64}$")
    auth_token: SecretStr = Field(default=SecretStr(""), repr=False, exclude=True)
    allowed_origins: tuple[str, ...] = ()
    allowed_source_names: tuple[str, ...] = Field(default=(), max_length=50)
    allow_remote_embedding: bool = False
    max_response_bytes: int = Field(default=262144, ge=512, le=262144)
    snippet_chars: int = Field(default=500, ge=1, le=500)

    @property
    def authority(self) -> str:
        return f"[{self.host}]:{self.port}" if ":" in self.host else f"{self.host}:{self.port}"

    @model_validator(mode="after")
    def _check(self) -> Self:
        return self.validate_boundary()

    def validate_boundary(self) -> Self:
        if not ip_address(self.host).is_loopback or "%" in self.host:
            raise ValueError("loopback_required")
        if not all(local_origin(value) for value in self.allowed_origins):
            raise ValueError("invalid_origin")
        if any(not n.strip() or n != n.strip() or len(n) > 200 for n in self.allowed_source_names):
            raise ValueError("invalid_source")
        if self.transport == "streamable-http" and not re.fullmatch(
            r"[!-~]+", self.auth_token.get_secret_value()
        ):
            raise ValueError("token_required")
        return self


class RepositoryConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
        hide_input_in_errors=True,
    )
    sqlite_path: Path = Path("app/storage/knowledge/knowledge.db")
    bm25_index_path: Path = Path("app/storage/search/bm25_index.pkl")
    qdrant_url: str = ""
    qdrant_read_key: SecretStr = Field(default=SecretStr(""), repr=False, exclude=True)
    qdrant_ca_cert: str = ""
    embedding_provider: str = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    cohere_api_key: SecretStr = Field(default=SecretStr(""), repr=False, exclude=True)
