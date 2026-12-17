"""Deliver a validated answer as JSON or server-sent events."""

import asyncio
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute

from app.api.v1.models import ChatQueryRequest
from app.api.v1.routes import services
from app.services.qa import ChatResponse, ChatService, QAError, QANotFoundError, QARequestError


class _JSONRoute(APIRoute):
    """Reject unsupported media types before FastAPI attempts body validation."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def require_json(request: Request):
            media_type = request.headers.get("content-type", "").partition(";")[0].strip()
            if media_type.lower() != "application/json":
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


@router.post(
    "/chat/query",
    operation_id="chatQuery",
    response_model=ChatResponse,
    responses={
        200: {"description": "JSON answer or SSE stream", "content": {"text/event-stream": {}}},
        400: {"description": "Invalid request"},
        404: {"description": "Context knowledge item not found"},
        415: {"description": "JSON required"},
        503: {"description": "Chat or LLM temporarily unavailable"},
    },
)
async def chat_query(request: Request, body: ChatQueryRequest) -> ChatResponse | StreamingResponse:
    """Return JSON by default. Request text/event-stream for meta, token and done/error events."""
    service = chat_service(request)
    try:
        await asyncio.to_thread(service.validate_request, body.query, body.conversation_id)
        await asyncio.to_thread(service.validate_context, body.context_knowledge_id)
        if _wants_stream(request):
            # Starlette iterates the sync generator in its thread pool. SecurityBoundary
            # already sets Cache-Control: no-store on all responses.
            frames = (
                _sse(event.event, event.data)
                for event in service.stream(
                    body.query,
                    conversation_id=body.conversation_id,
                    context_knowledge_id=body.context_knowledge_id,
                )
            )
            return StreamingResponse(
                frames, media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
            )

        return await asyncio.to_thread(
            service.ask,
            body.query,
            conversation_id=body.conversation_id,
            context_knowledge_id=body.context_knowledge_id,
        )
    except QANotFoundError as error:
        raise HTTPException(404, "Knowledge item not found") from error
    except QARequestError as error:
        raise HTTPException(400, "Invalid request") from error
    except QAError as error:
        raise HTTPException(503, "Answer unavailable") from error
