"""Operational views require a current accounts principal."""

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.services.ops.health import ReadinessReport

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


@router.get("/admin/readiness", operation_id="getAdminReadiness", response_model=ReadinessReport)
async def readiness(request: Request) -> ReadinessReport:
    state = request.app.state
    if not state.accounts:
        raise HTTPException(404, "Not found")
    if not state.health:
        return ReadinessReport(
            status="unavailable", generated_at=None, age_seconds=None, fresh=False, checks=()
        )
    report: ReadinessReport = state.health.report()
    return report
