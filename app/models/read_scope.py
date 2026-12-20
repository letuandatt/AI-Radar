"""Immutable visibility rules for a single request."""

from dataclasses import dataclass
from typing import TypedDict
from urllib.parse import urlsplit


@dataclass(frozen=True)
class ReadScope:
    sources: frozenset[tuple[str, str]]

    def allows(self, kind: str, name: str) -> bool:
        return (kind, name) in self.sources


def visibility(scope: ReadScope | None) -> tuple[str, list[str]]:
    """Use only with knowledge_objects. None is the trusted internal/admin scope."""
    if scope is None:
        return "1", []
    if not scope.sources:
        return "0", []
    slots = ",".join("(?,?)" for _ in scope.sources)
    return f"(source_type,source_name) IN (VALUES {slots})", [
        v for pair in sorted(scope.sources) for v in pair
    ]


def public_link(url: str) -> str:
    try:
        parts = urlsplit(url)
        if (
            parts.scheme in {"https", "http"}
            and parts.hostname
            and parts.username is None
            and "\\" not in url
            and not any(ord(c) < 33 for c in url)
        ):
            return parts._replace(query="", fragment="").geturl()
    except ValueError:
        pass
    return ""


class ScopeOptions(TypedDict, total=False):
    scope: ReadScope


def scoped(scope: ReadScope | None) -> ScopeOptions:
    return {"scope": scope} if scope is not None else {}
