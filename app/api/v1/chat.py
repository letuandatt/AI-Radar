"""Deliver a validated answer as JSON or server-sent events."""

import asyncio
import json
import sqlite3
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute

from app.api.dependencies import principal, read_scope, write_guard
from app.api.v1.models import ChatQueryRequest
from app.api.v1.routes import services
from app.models.read_scope import scoped
from app.services.identity.limits import Limited
from app.services.identity.quota import Quota, quota
from app.services.qa import ChatResponse, ChatService, QAError, QANotFoundError, QARequestError


class _JSONRoute(APIRoute):
    """Reject unsupported media types before FastAPI attempts body validation."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def require_json(request: Request):
            media_type = request.headers.get("content-type", "").partition(";")[0].strip()
            if request.method == "POST" and media_type.lower() != "application/json":
                raise HTTPException(415, "JSON required")
            return await handler(request)

        return require_json


router = APIRouter(prefix="/api/v1", route_class=_JSONRoute)


def chat_service(request: Request) -> ChatService:
    service: ChatService | None = services(request).chat
    if service is None:
        raise HTTPException(503, "Chat is unavailable in this runtime")
    return service


def _wants_stream(request: Request) -> bool:
    for entry in request.headers.get("accept", "").lower().split(","):
        media_type, *params = entry.split(";")
        if media_type.strip() != "text/event-stream":
            continue
        quality = next((p.split("=", 1)[1] for p in params if p.strip().startswith("q=")), "1")
        try:
            if 0 < float(quality) <= 1:
                return True
        except ValueError:
            continue
    return False


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def admission(request: Request, take: bool = False, pin: str | None = None) -> Quota:
    actor = principal(request)
    guard = write_guard(request, "chat.ask")
    if not actor or not actor.account_id or not guard:
        raise HTTPException(404, "Account quota unavailable")
    try:
        return quota(
            request.app.state.accounts.sessions,
            actor.account_id,
            request.app.state.web_config.chat_daily_limit,
            guard,
            take=take,
            scope=read_scope(request),
            pin=pin,
        )
    except Limited as error:
        raise HTTPException(
            429, "Daily chat limit reached", headers={"Retry-After": str(error.seconds)}
        ) from error
    except sqlite3.Error as error:
        raise HTTPException(503, "Quota unavailable") from error


@router.get("/me/quota", operation_id="getMyQuota", response_model=Quota)
def my_quota(request: Request) -> Quota:
    return admission(request)


def recheck(request: Request) -> None:
    guard = write_guard(request, "chat.ask")
    if guard:
        with request.app.state.identity.connection() as db:
            guard(db)


@router.post(
    "/chat/query",
    operation_id="chatQuery",
    response_model=ChatResponse,
    responses={
        200: {"description": "JSON answer or SSE stream", "content": {"text/event-stream": {}}},
        400: {"description": "Invalid request"},
        404: {"description": "Context knowledge item not found"},
        415: {"description": "JSON required"},
        429: {"description": "Daily chat quota exhausted"},
        503: {"description": "Chat or LLM temporarily unavailable"},
    },
)
async def chat_query(request: Request, body: ChatQueryRequest) -> ChatResponse | StreamingResponse:
    """Return JSON by default. Request text/event-stream for meta, token and done/error events."""
    service = chat_service(request)
    try:
        await asyncio.to_thread(service.validate_request, body.query, body.conversation_id)
        options = scoped(read_scope(request))
        await asyncio.to_thread(service.validate_context, body.context_knowledge_id, **options)
        if principal(request) is not None:
            await asyncio.to_thread(admission, request, True, body.context_knowledge_id)
        if _wants_stream(request):
            # Starlette iterates the sync generator in its thread pool. SecurityBoundary
            # already sets Cache-Control: no-store on all responses.
            def frames():
                try:
                    stream = service.stream(
                        body.query,
                        conversation_id=body.conversation_id,
                        context_knowledge_id=body.context_knowledge_id,
                        **options,
                    )
                    while True:
                        recheck(request)
                        event = next(stream, None)
                        if event is None:
                            break
                        recheck(request)
                        yield _sse(event.event, event.data)
                except (HTTPException, sqlite3.Error):
                    yield _sse(
                        "error", {"code": "access_revoked", "message": "Session unavailable"}
                    )

            return StreamingResponse(
                frames(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
            )

        answer = await asyncio.to_thread(
            service.ask,
            body.query,
            conversation_id=body.conversation_id,
            context_knowledge_id=body.context_knowledge_id,
            **options,
        )
        await asyncio.to_thread(recheck, request)
        return answer
    except QANotFoundError as error:
        raise HTTPException(404, "Knowledge item not found") from error
    except QARequestError as error:
        raise HTTPException(400, "Invalid request") from error
    except QAError as error:
        raise HTTPException(503, "Answer unavailable") from error
