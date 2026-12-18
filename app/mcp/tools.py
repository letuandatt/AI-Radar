"""Only allowlisted fields from authorized, live rows cross the MCP boundary."""

import math
import re
from dataclasses import dataclass
from datetime import timezone
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from pydantic_core import to_json

from app.integrations.external.config import host_name
from app.models.knowledge_object import KnowledgeObject
from app.services.extraction.content_sanitizer import ContentSanitizer
from app.services.repository.access_service import RepositoryAccessService
from app.services.repository.browse_models import BrowseQuery
from app.services.repository.browse_service import BrowseService

from .config import MCPConfig
from .readonly import EmbeddingBlocked, Search

_TYPES = ("rss", "github", "huggingface")
_SECRET = re.compile(
    r"(?i)\b(?:bearer\s+|(?:[\w-]*(?:token|secret|password|api[_-]?key|signature))"
    r"""["']?\s*[:=]\s*["']?)[^\s]+|(?:sk-|ghp_|github_pat_)[\w-]{8,}"""
    r"|(?:file://|[a-z]:\\|/(?:home|etc|opt|Users|var|tmp|mnt|workspace)/)\S+"
)
_LINK = re.compile(r"https?://\S+", re.I)


def safe_url(value: str | None) -> str | None:
    if not value or len(value) > 2048 or any(ord(c) < 33 or ord(c) > 126 for c in value):
        return None
    try:
        url = urlsplit(value)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username is not None
            or url.port not in (None, 80, 443)
            or "?" in value
            or "#" in value
            or not re.fullmatch(r"[/A-Za-z0-9._~+-]*", url.path)
            or re.search(r"(?i)token|secret|api[_-]?key|[a-z0-9_-]{48,}", url.path)
            or _SECRET.search(value)
        ):
            return None
        host_name(url.hostname)
        return value
    except ValueError:
        return None


def clean(value: str) -> str:
    text = ContentSanitizer().sanitize(value)
    text = _LINK.sub(lambda m: safe_url(m.group()) or "[redacted]", text)
    return _SECRET.sub("[redacted]", text)


def identity(obj: KnowledgeObject) -> dict[str, Any]:
    when = obj.published_at
    if when and when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return dict(
        id=obj.id,
        title=clean(obj.title),
        source_type=obj.source_type,
        source_name=clean(obj.source_name),
        source_url=safe_url(obj.source_url),
        published_at=when.astimezone(timezone.utc).isoformat() if when else None,
    )


def labels(obj: KnowledgeObject) -> dict[str, Any]:
    return dict(
        topics=[clean(t) for t in obj.metadata.topics],
        entities=[clean(e) for e in obj.metadata.entities],
    )


@dataclass(frozen=True)
class KnowledgeTools:
    retrieval: Search
    browse: BrowseService
    access: RepositoryAccessService
    config: MCPConfig

    def _fits(self, payload: dict[str, Any]) -> bool:
        # FastMCP emits both the structured payload and its escaped text representation.
        text = to_json(payload, indent=2).decode()
        return len(to_json(payload)) + len(to_json(text)) + 144 <= self.config.max_response_bytes

    def _read(self, item_id: str) -> KnowledgeObject | None:
        obj = self.access.get_knowledge_object(item_id)
        if (
            obj
            and obj.id == item_id
            and obj.source_name in self.config.allowed_source_names
            and obj.source_type in _TYPES
        ):
            return obj
        return None

    def get_knowledge_item(self, item_id: str) -> dict[str, Any]:
        try:
            if str(UUID(item_id)) != item_id.lower():
                raise ValueError
        except (ValueError, AttributeError, TypeError):
            return {"error": "invalid_item_id"}
        try:
            obj = self._read(item_id.lower()) if self.config.allowed_source_names else None
            if not obj:
                return {"found": False}
            item = identity(obj)
            item["citations"] = (
                [{"title": item["title"], "url": item["source_url"]}] if item["source_url"] else []
            )
            item["metadata"] = {
                **labels(obj),
                "summary": clean(obj.metadata.summary),
                "relevance_score": obj.metadata.relevance_score,
            }
            text = clean(obj.content_text)
            item["content_text"] = text
            out = {
                "found": True,
                "item": item,
                "truncated": len(obj.content_text) > 10000 or len(obj.metadata.summary) > 10000,
            }
            if self._fits(out):
                return out
            out["truncated"] = True
            low, high = 0, len(text)
            while low < high:
                mid = (low + high + 1) // 2
                item["content_text"] = text[:mid]
                if self._fits(out):
                    low = mid
                else:
                    high = mid - 1
            item["content_text"] = text[:low]
            if not self._fits(out):
                out["item"] = {"id": obj.id}
            return out
        except Exception:
            return {"error": "repository_unavailable"}

    def list_recent_items(self, limit: int = 20) -> dict[str, Any]:
        if type(limit) is not int:
            return {"error": "invalid_limit"}
        out: dict[str, Any] = {"items": [], "truncated": False}
        if not self.config.allowed_source_names:
            return out
        try:
            page = self.browse.search(
                BrowseQuery(
                    source_names=list(self.config.allowed_source_names),
                    source_types=list(_TYPES),
                    limit=max(1, min(100, limit)),
                )
            )
            for row in page.items:
                obj = self._read(row.id)
                if not obj:
                    continue
                summary = clean(obj.metadata.summary)
                limit_chars = self.config.snippet_chars
                out["truncated"] |= len(summary) > limit_chars
                out["items"].append({**identity(obj), "summary": summary[:limit_chars]})
                if not self._fits(out):
                    out["items"].pop()
                    out["truncated"] = True
                    break
            return out
        except Exception:
            return {"error": "repository_unavailable"}

    def search_knowledge(
        self, query: str, top_k: int = 10, source_types: list[str] | None = None
    ) -> dict[str, Any]:
        if (
            not isinstance(query, str)
            or not 1 <= len(query.strip()) <= 1000
            or type(top_k) is not int
            or source_types is not None
            and (not isinstance(source_types, list) or any(t not in _TYPES for t in source_types))
        ):
            return {"error": "invalid_search"}
        query = query.strip()
        top_k = max(1, min(50, top_k))
        out: dict[str, Any] = {
            "query": query,
            "method": "hybrid",
            "total_matches": 0,
            "results": [],
            "truncated": False,
        }
        if not self._fits(out):
            out.update(query="", truncated=True)
        if not self.config.allowed_source_names:
            return out
        try:
            requested = (
                BrowseQuery(source_types=sorted(set(source_types)))
                if source_types
                else (BrowseQuery())
            )
            allowed = BrowseQuery(
                source_names=list(self.config.allowed_source_names), source_types=list(_TYPES)
            )
            candidates = self.browse.matching_ids(requested) & self.browse.matching_ids(allowed)
            if not candidates:
                return out
        except Exception:
            return {"error": "repository_unavailable"}
        try:
            results = self.retrieval.search(
                query, top_k=top_k, method="hybrid", candidate_ids=candidates
            ).results
        except EmbeddingBlocked:
            return {"error": "remote_embedding_blocked"}
        except Exception:
            return {"error": "search_unavailable"}
        seen: set[str] = set()
        try:
            for hit in results:
                key = hit.knowledge_id
                if key not in candidates or key in seen or not math.isfinite(hit.relevance_score):
                    continue
                obj = self._read(key)
                if not obj or source_types and obj.source_type not in source_types:
                    continue
                seen.add(key)
                row = identity(obj)
                summary = clean(obj.metadata.summary)
                size = self.config.snippet_chars
                row.update(
                    knowledge_id=row.pop("id"),
                    snippet=summary[:size],
                    relevance_score=hit.relevance_score,
                    **labels(obj),
                )
                out["truncated"] |= len(summary) > size
                out["results"].append(row)
                out["total_matches"] = len(out["results"])
                if not self._fits(out):
                    out["results"].pop()
                    out["total_matches"] -= 1
                    out["truncated"] = True
                    break
                if out["total_matches"] == top_k:
                    break
            return out
        except Exception:
            return {"error": "repository_unavailable"}
