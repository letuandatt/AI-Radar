"""Versioned endpoints. Blocking I/O and provider work run outside the event loop."""

import asyncio
from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel

from app.api.dependencies import limit_search, principal, read_scope, write_guard
from app.api.v1.models import DigestView, SchemaField, SearchRequest, Status, UISchema
from app.models.read_scope import ReadScope, public_link, scoped
from app.services.identity.reviews import reviewed
from app.services.knowledge.models import ManualAddError, ManualAddRequest, ManualAddResult
from app.services.ops.health import PublicReadiness
from app.services.ops.health import Status as ReadinessStatus
from app.services.repository.browse_models import BrowseDetail, BrowsePage, BrowseQuery
from app.services.repository.query_models import RepositoryStatistics, SourceHealth
from app.services.retrieval.retrieval_models import RetrievalResponse

router = APIRouter(prefix="/api/v1")


def services(request: Request):
    """Reject unbound schema-only applications rather than creating dependencies."""
    bound = request.app.state.services
    if bound is None:
        raise HTTPException(503, "Services unavailable")
    return bound


@router.get("/health", operation_id="getHealth", response_model=Status)
async def health() -> Status:
    """Report API liveness only."""
    return Status(status="ok")


@router.get(
    "/ready",
    operation_id="getReadiness",
    response_model=PublicReadiness,
    responses={503: {"model": PublicReadiness}},
)
async def ready(request: Request, response: Response) -> PublicReadiness:
    """Read the latest bounded snapshot without contacting a dependency."""
    monitor = request.app.state.health
    status: ReadinessStatus = monitor.report().status if monitor else "unavailable"
    if status == "unavailable":
        response.status_code = 503
    return PublicReadiness(status=status)


@router.get("/statistics", operation_id="getStatistics", response_model=RepositoryStatistics)
async def statistics(request: Request):
    """Return aggregate counts from the repository gateway."""
    return await asyncio.to_thread(services(request).browse.access.get_statistics)


@router.get("/source-health", operation_id="getSourceHealth", response_model=list[SourceHealth])
async def source_health(request: Request):
    """Return source counts and observation timestamps."""
    return await asyncio.to_thread(services(request).browse.access.get_source_health)


@router.get("/knowledge", operation_id="listKnowledge", response_model=BrowsePage)
async def knowledge(request: Request, query: Annotated[BrowseQuery, Query()]):
    """Read a bounded page with repeatable source/topic query parameters."""
    return await asyncio.to_thread(
        services(request).browse.search, query, **scoped(read_scope(request))
    )


@router.post(
    "/knowledge",
    operation_id="addKnowledge",
    response_model=ManualAddResult,
    responses={
        409: {"description": "Busy or item in trash"},
        415: {"description": "JSON required"},
    },
)
async def add_knowledge(request: Request, body: ManualAddRequest):
    """Add one URL; network and provider credentials stay in backend services."""
    if (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(415, "JSON required")
    service = services(request).manual_add
    if service is None:
        raise HTTPException(503, "Manual add is unavailable in this runtime")
    try:
        guard = write_guard(request, "knowledge.add")
        if guard is None:
            return await service.add(body)

        def check(db):
            try:
                guard(db)
            except HTTPException as exc:
                raise ManualAddError(exc.status_code, "Session unavailable") from exc

        return await service.add(body, guard=check)
    except ManualAddError as error:
        raise HTTPException(error.status, str(error)) from error


@router.post("/knowledge/search", operation_id="filterKnowledge", response_model=BrowsePage)
async def filter_knowledge(request: Request, query: BrowseQuery):
    """Read a bounded page using structured JSON filters."""
    return await asyncio.to_thread(
        services(request).browse.search, query, **scoped(read_scope(request))
    )


class SourceFacet(BaseModel):
    source_type: str
    source_name: str


@router.get(
    "/knowledge/facets", operation_id="getKnowledgeFacets", response_model=list[SourceFacet]
)
async def facets(request: Request):
    return await asyncio.to_thread(services(request).browse.facets, read_scope(request))


@router.get("/knowledge/{item_id}", operation_id="getKnowledge", response_model=BrowseDetail)
async def detail(request: Request, item_id: str):
    """Return only typed content and provenance fields."""
    scope = read_scope(request)
    if scope is not None and not await asyncio.to_thread(
        services(request).browse.contains, item_id, scope
    ):
        raise HTTPException(404, "Knowledge item not found")
    obj = await asyncio.to_thread(services(request).app_service.get_knowledge_object, item_id)
    if obj is None or (scope is not None and not scope.allows(obj.source_type, obj.source_name)):
        raise HTTPException(404, "Knowledge item not found")
    item = BrowseDetail.model_validate(obj.model_dump())
    if scope is not None:
        item.source_url = public_link(item.source_url)
    return item


def restrict(
    result: RetrievalResponse, ids: frozenset[str], scope: ReadScope | None
) -> RetrievalResponse:
    if scope is None:
        return result
    hits = [
        hit.model_copy(update={"source_url": public_link(hit.source_url or "") or None})
        for hit in result.results
        if hit.knowledge_id in ids and scope.allows(hit.source_type, hit.source_name)
    ]
    return result.model_copy(update={"results": hits, "total_matches": len(hits)})


def check_search(request: Request, method: str) -> None:
    actor = principal(request)
    if actor and "search.semantic" not in actor.permissions and method != "keyword":
        raise HTTPException(403, "Sign in for semantic search")
    engine = services(request).retrieval
    if engine is None:
        raise HTTPException(503, "Retrieval unavailable")
    monitor = request.app.state.health
    offline = monitor and any(c.name == "bm25" and not c.healthy for c in monitor.report().checks)
    if actor and method == "keyword" and (not engine.keyword_ready or offline):
        raise HTTPException(503, "Keyword index unavailable. Rebuild BM25 locally.")
    limit_search(request)


@router.get(
    "/knowledge/{item_id}/related", operation_id="getRelated", response_model=RetrievalResponse
)
async def related(request: Request, item_id: str, top_k: int = Query(default=3, ge=1, le=20)):
    """Find related items without exposing vectors or provider configuration."""
    bound = services(request)
    actor = principal(request)
    guest = actor is not None and actor.role == "guest"
    item = await detail(request, item_id)
    await asyncio.to_thread(check_search, request, "keyword" if guest else "vector")
    scope = read_scope(request)
    if scope is None:
        return await asyncio.to_thread(bound.retrieval.get_related_items, item_id, top_k=top_k)
    ids = await asyncio.to_thread(bound.browse.matching_ids, BrowseQuery(), scope=scope) - {item_id}
    if not ids:
        return RetrievalResponse(
            query=f"related_to:{item_id}", method="keyword" if guest else "vector"
        )
    if guest:
        result = await asyncio.to_thread(
            bound.retrieval.search,
            item.title[:1000],
            method="keyword",
            top_k=top_k,
            candidate_ids=ids,
        )
    else:
        result = await asyncio.to_thread(
            bound.retrieval.get_related_items, item_id, top_k=top_k, candidate_ids=ids
        )
    return restrict(result, ids, scope)


@router.post("/retrieval/search", operation_id="searchKnowledge", response_model=RetrievalResponse)
async def search(request: Request, body: SearchRequest):
    """Rank eligible live records; both retrieval branches apply the same ID restriction."""
    bound = services(request)
    await asyncio.to_thread(check_search, request, body.method)
    scope = read_scope(request)

    query = body.filters or BrowseQuery()
    allowed = {"source_types", "source_names", "topics", "published_after", "published_before"}

    if body.filters is not None and body.filters.model_fields_set - allowed:
        raise HTTPException(400, "Ranking search does not accept pagination or sorting")

    candidate_ids = await asyncio.to_thread(bound.browse.matching_ids, query, **scoped(scope))
    result = await asyncio.to_thread(
        bound.retrieval.search,
        body.query,
        top_k=body.top_k,
        method=body.method,
        candidate_ids=candidate_ids,
    )

    return restrict(result, candidate_ids, scope).model_copy(
        update={
            "filters_applied": query.model_dump(mode="json", include=allowed, exclude_none=True)
            if body.filters is not None
            else None
        }
    )


async def saved_digest(request: Request, day: str) -> DigestView:
    """Read a cached digest without invoking generation or delivery."""
    scope = read_scope(request)
    if scope is not None:
        rows = await asyncio.to_thread(reviewed, request.app.state.identity, scope, 1, day)
        result = rows[0] if rows else None
    else:
        result = await asyncio.to_thread(services(request).browse.access.get_digest, day)
    if result is None:
        raise HTTPException(404, "Saved digest not found")
    return DigestView.model_validate(result.model_dump())


@router.get("/digest", operation_id="getDigest", response_model=DigestView)
async def digest(request: Request, date: date):
    """Read the saved digest for an explicit UTC date."""
    return await saved_digest(request, date.isoformat())


@router.get("/digest/history", operation_id="getDigestHistory", response_model=list[str])
async def history(request: Request, limit: int = Query(default=30, ge=1, le=366)):
    """List available archive dates newest first."""
    scope = read_scope(request)
    if scope is not None:
        rows = await asyncio.to_thread(reviewed, request.app.state.identity, scope, limit)
        return [d.digest_date for d in rows]
    return await asyncio.to_thread(services(request).browse.access.get_digest_history, limit)


@router.get("/digest/latest", operation_id="getLatestDigest", response_model=DigestView)
async def latest(request: Request):
    """Read the most recent saved digest."""
    dates = await history(request, 1)
    if not dates:
        raise HTTPException(404, "Saved digest not found")
    return await saved_digest(request, dates[0])


@router.get("/schema/{kind}", operation_id="getUISchema", response_model=UISchema)
async def schema(kind: str) -> UISchema:
    """Describe allowlisted field renderers for knowledge components."""
    definitions = {
        "table": [
            ("title", "Title", "text", False),
            ("source_type", "Source", "text", True),
            ("published_at", "Published", "date", True),
            ("topics", "Topics", "tags", False),
            ("relevance_score", "Relevance", "score", False),
        ],
        "filter": [
            ("source_types", "Sources", "multiselect", False),
            ("source_names", "Source names", "multiselect", False),
            ("topics", "Topics", "multiselect", False),
            ("published_at", "Publication dates", "date-range", False),
        ],
        "detail": [
            ("title", "Title", "text", False),
            ("source_name", "Source", "text", False),
            ("published_at", "Published", "date", False),
            ("fetched_at", "Collected", "date", False),
            ("summary", "Summary", "text", False),
            ("topics", "Topics", "tags", False),
            ("entities", "Entities", "tags", False),
            ("relevance_score", "AI relevance", "score", False),
            ("content_text", "Content", "text", False),
        ],
    }

    if kind not in definitions:
        raise HTTPException(404, "Schema not found")

    return UISchema(
        fields=[
            SchemaField.model_validate(dict(key=k, label=label, renderer=renderer, sortable=sort))
            for k, label, renderer, sort in definitions[kind]
        ]
    )
