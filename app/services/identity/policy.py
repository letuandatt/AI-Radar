"""Web grants are assigned on the server. No defaults for unknown operations."""

from dataclasses import dataclass

PUBLIC = frozenset({"health.read", "content.read", "digest.read", "search.read", "schema.read"})
MEMBER = PUBLIC | {"feedback.self", "chat.ask", "search.semantic"}
ADMIN = MEMBER | {
    "operations.read",
    "knowledge.add",
    "monitoring.read",
    "deliveries.read",
    "integrations.read",
    "integrations.write",
}
GRANTS = {"guest": PUBLIC, "user": MEMBER, "admin": ADMIN}

# Keys must be actual FastAPI route templates, including method.
POLICY = {
    ("GET", "/health"): "health.read",
    ("GET", "/ready"): "health.read",
    ("GET", "/schema/{kind}"): "schema.read",
    ("GET", "/knowledge"): "content.read",
    ("POST", "/knowledge/search"): "content.read",
    ("GET", "/knowledge/{item_id}"): "content.read",
    ("GET", "/knowledge/{item_id}/related"): "search.read",
    ("POST", "/retrieval/search"): "search.read",
    ("GET", "/digest"): "digest.read",
    ("GET", "/digest/latest"): "digest.read",
    ("GET", "/digest/history"): "digest.read",
    ("GET", "/knowledge/{item_id}/feedback"): "feedback.self",
    ("PUT", "/knowledge/{item_id}/feedback"): "feedback.self",
    ("GET", "/feedback/preferences"): "feedback.self",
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
PENDING = {
    "content.read",
    "search.read",
    "digest.read",
    "feedback.self",
    "chat.ask",
    "search.semantic",
}


@dataclass(frozen=True)
class Principal:
    account_id: str | None
    role: str
    auth_version: int | None

    @property
    def permissions(self) -> frozenset[str]:
        return GRANTS[self.role] - PENDING
