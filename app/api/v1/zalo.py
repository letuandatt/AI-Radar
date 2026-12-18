"""Private ingress. Deliberately absent from the browser client contract."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.integrations.zalo.handler import WebhookResult, ZaloWebhookHandler

router = APIRouter(include_in_schema=False)
PATH = "/api/webhook/zalo"


@router.post(PATH)
async def receive(request: Request) -> JSONResponse:
    handler: ZaloWebhookHandler | None = getattr(request.app.state.services, "zalo", None)
    if handler is None:
        result = WebhookResult(503)
    elif (
        request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json"
        or request.headers.get("content-encoding", "identity") != "identity"
    ):
        result = WebhookResult(415)
    else:
        result = await run_in_threadpool(
            handler.handle, await request.body(), request.headers.getlist("x-zevent-signature")
        )
    return JSONResponse(
        {"ok": result.ok, "duplicate": result.duplicate}, status_code=result.http_status
    )
