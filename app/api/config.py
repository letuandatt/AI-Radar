"""Backend-only web settings. Never export this model through HTTP."""

from ipaddress import ip_address
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class PublicSource(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    source_type: Literal["rss", "github", "huggingface"]
    source_name: str = Field(min_length=1, max_length=256, pattern=r"^[^*?]+$")

    @model_validator(mode="after")
    def exact(self) -> Self:
        if not self.source_name.strip() or self.source_name != self.source_name.strip():
            raise ValueError("Use an exact source name")
        return self


class WebConfig(BaseSettings):
    """Local by default; remote binding requires explicit authentication."""

    model_config = SettingsConfigDict(
        env_prefix="WEB_", env_file=".env.web", extra="ignore", hide_input_in_errors=True
    )
    enabled: bool = False
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    allowed_hosts: list[str] = ["127.0.0.1", "localhost", "[::1]"]
    origins: list[str] = ["http://127.0.0.1:5173", "http://localhost:5173"]
    auth_mode: Literal["legacy", "accounts"] = "legacy"
    public_origin: str = ""
    csrf_secret: SecretStr = SecretStr("")
    chat_daily_limit: int = Field(default=20, ge=0, le=1000000)
    public_sources: list[PublicSource] = Field(default_factory=list, max_length=100)
    account_mail_enabled: bool = False
    mail_tracking_disabled: bool = False
    trusted_proxy: bool = False
    registration_enabled: bool = False
    username: str = ""
    password: SecretStr = SecretStr("")
    docs_enabled: bool = False
    email_callbacks_enabled: bool = False
    startup_timeout: float = Field(default=15, gt=0, le=120)

    def publication(self, configured: bool):
        from app.models.read_scope import ReadScope
        from app.services.identity.consent import Publication

        return Publication(
            ReadScope(frozenset((p.source_type, p.source_name) for p in self.public_sources)),
            self.public_origin,
            self.enabled
            and self.auth_mode == "accounts"
            and self.email_callbacks_enabled
            and configured
            and self.public_origin.startswith("https://"),
        )

    @model_validator(mode="after")
    def validate_security(self) -> Self:
        """Reject partial credentials, wildcard hosts and insecure remote binding."""
        password = self.password.get_secret_value()
        if bool(self.username) != bool(password):
            raise ValueError("Both WEB_USERNAME and WEB_PASSWORD are required")
        if password and len(password) < 16:
            raise ValueError("WEB_PASSWORD must contain at least 16 characters")
        if not self.allowed_hosts or any("*" in host for host in self.allowed_hosts):
            raise ValueError("Explicit WEB_ALLOWED_HOSTS are required")
        local = self.host == "localhost" or ip_address(self.host).is_loopback
        if self.auth_mode == "accounts":
            origin = urlsplit(self.public_origin)
            public = origin.hostname not in {"localhost", "127.0.0.1", "::1"}
            if public:
                name = origin.hostname or ""
                try:
                    routable = ip_address(name).is_global
                except ValueError:
                    routable = (
                        "." in name
                        and not name.rstrip(".").endswith((".local", ".localhost", ".internal"))
                        and not name.replace(".", "").isdigit()
                    )
                if not routable:
                    raise ValueError("Use a public host for account links")
            elif self.trusted_proxy:
                raise ValueError("A trusted proxy requires a public HTTPS origin")
            if public and (
                not self.trusted_proxy
                or origin.scheme != "https"
                or self.allowed_hosts != [origin.hostname]
                or self.origins != [self.public_origin]
            ):
                raise ValueError("Use a trusted loopback proxy with one HTTPS origin")
            if self.account_mail_enabled and (not public or not self.mail_tracking_disabled):
                raise ValueError(
                    "Account mail requires a public HTTPS origin and disabled tracking"
                )
            if (
                not local
                or password
                or self.public_origin not in self.origins
                or (
                    not public
                    and any(
                        host not in {"localhost", "127.0.0.1", "[::1]"}
                        for host in self.allowed_hosts
                    )
                )
                or origin.port == 0
                or origin.netloc.endswith(":")
                or len(self.csrf_secret.get_secret_value().strip().encode()) < 32
            ):
                raise ValueError("Accounts require loopback, explicit local origin and private key")
        elif self.registration_enabled or self.account_mail_enabled:
            raise ValueError("Registration requires accounts mode")
        if not local and not password:
            raise ValueError("Non-loopback binding requires authentication and HTTPS termination")
        for item in self.origins:
            parsed = urlsplit(item)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path
                or parsed.query
                or parsed.fragment
                or "*" in item
            ):
                raise ValueError("Origins must be explicit HTTP(S) origins without paths")
        return self
