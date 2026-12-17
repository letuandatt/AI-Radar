"""Read-only operational data. Neither endpoint probes a provider."""

import sqlite3
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BeforeValidator

from app.api.v1.models import LLMStatus, LLMUsageSummary
from app.api.v1.routes import services

router = APIRouter(prefix="/api/v1/llm")


def _integer_days(value: object) -> object:
    if isinstance(value, str) and not (value.isascii() and value.isdecimal()):
        raise ValueError("Expected whole days")
    return value


@router.get("/status", operation_id="getLlmStatus", response_model=LLMStatus)
def status(request: Request) -> LLMStatus:
    """Read the main chain's current budget and configured limits."""
    read = services(request).llm_status
    if read is None:
        raise HTTPException(503, "LLM status unavailable")
    try:
        return LLMStatus.model_validate(read())
    except RuntimeError:
        raise HTTPException(503, "LLM status unavailable") from None


@router.get("/usage", operation_id="getLlmUsage", response_model=LLMUsageSummary)
def usage(
    request: Request,
    days: Annotated[int, Query(ge=1, le=30), BeforeValidator(_integer_days)] = 1,
) -> LLMUsageSummary:
    """Read stored usage even when there is no active gateway."""
    read = services(request).llm_usage
    if read is None:
        raise HTTPException(503, "LLM usage unavailable")
    try:
        return LLMUsageSummary.model_validate(read(days))
    except sqlite3.Error:
        raise HTTPException(503, "LLM usage unavailable") from None
