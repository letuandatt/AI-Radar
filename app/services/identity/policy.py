"""Web grants are assigned on the server. No defaults for unknown operations."""

from dataclasses import dataclass

PUBLIC = frozenset({"health.read", "content.read", "digest.read", "search.read", "schema.read"})
MEMBER = PUBLIC | {"profile.self", "feedback.self", "chat.ask", "search.semantic"}
ADMIN = MEMBER | {
    "operations.read",
    "accounts.manage",
    "audit.read",
    "knowledge.add",
    "monitoring.read",
    "deliveries.read",
    "integrations.read",
    "integrations.write",
}
GRANTS = {"guest": PUBLIC, "user": MEMBER, "admin": ADMIN}

# Keys must be actual FastAPI route templates, including method.
POLICY = {
    ("GET", "/admin/readiness"): "monitoring.read",
    ("GET", "/metrics"): "monitoring.read",
    ("GET", "/admin/accounts"): "accounts.manage",
    ("PUT", "/admin/accounts/{account_id}/role"): "accounts.manage",
    ("PUT", "/admin/accounts/{account_id}/status"): "accounts.manage",
    ("POST", "/admin/accounts/{account_id}/revoke-sessions"): "accounts.manage",
    ("GET", "/admin/security-events"): "audit.read",
    ("POST", "/auth/reauthenticate"): "profile.self",
    ("GET", "/me/profile"): "profile.self",
    ("PUT", "/me/profile"): "profile.self",
    ("PUT", "/me/password"): "profile.self",
    ("GET", "/me/notifications"): "profile.self",
    ("PUT", "/me/notifications"): "profile.self",
    ("GET", "/health"): "health.read",
    ("GET", "/ready"): "health.read",
    ("GET", "/schema/{kind}"): "schema.read",
    ("GET", "/knowledge"): "content.read",
    ("POST", "/knowledge/search"): "content.read",
    ("GET", "/knowledge/facets"): "content.read",
    ("GET", "/knowledge/{item_id}"): "content.read",
    ("GET", "/knowledge/{item_id}/related"): "search.read",
    ("POST", "/retrieval/search"): "search.read",
    ("GET", "/digest"): "digest.read",
    ("GET", "/digest/latest"): "digest.read",
    ("GET", "/digest/history"): "digest.read",
    ("GET", "/knowledge/{item_id}/feedback"): "feedback.self",
    ("PUT", "/knowledge/{item_id}/feedback"): "feedback.self",
    ("GET", "/feedback/preferences"): "feedback.self",
    ("GET", "/me/quota"): "chat.ask",
    ("POST", "/chat/query"): "chat.ask",
    ("POST", "/knowledge"): "knowledge.add",
    ("GET", "/statistics"): "operations.read",
    ("GET", "/source-health"): "operations.read",
    ("GET", "/llm/status"): "monitoring.read",
    ("GET", "/llm/usage"): "monitoring.read",
    ("GET", "/admin/activity"): "monitoring.read",
    ("GET", "/notifications"): "deliveries.read",
    ("GET", "/notifications/{delivery_id}"): "deliveries.read",
    ("GET", "/admin/integrations"): "integrations.read",
    ("PUT", "/admin/integrations/{channel}"): "integrations.write",
}


@dataclass(frozen=True)
class Principal:
    account_id: str | None
    role: str
    auth_version: int | None

    @property
    def permissions(self) -> frozenset[str]:
        return GRANTS[self.role]
