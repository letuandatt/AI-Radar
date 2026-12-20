"""Operational views require a current accounts principal."""

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1")


class MetricsView(BaseModel):
    generated_at: datetime
    scope: Literal["process"]
    counters: dict[str, dict[str, float]]
    gauges: dict[str, dict[str, float]]
    histograms: dict[str, dict[str, Any]]


@router.get("/metrics", operation_id="getMetrics", response_model=MetricsView)
def metrics(request: Request):
    state = request.app.state
    if not state.accounts or not state.metrics_enabled:
        raise HTTPException(404, "Not found", headers={"Cache-Control": "no-store"})
    return state.metrics.snapshot()
