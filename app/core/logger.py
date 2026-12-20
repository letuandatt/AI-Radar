"""Operational logs are built from safe fields, never formatted user messages."""

import json
import logging
import math
import os
import re
import sys
import threading
from datetime import UTC, datetime

from app.config.constants import DEFAULT_LOG_LEVEL
from app.core.context import request_id, run_id

EVENTS = frozenset(
    {
        "request_complete",
        "request_failed",
        "run_start",
        "run_complete",
        "run_saved",
        "startup",
        "shutdown",
        "startup_failed",
        "job_failed",
        "dependency_failure",
    }
)
NUMERIC = ("duration_ms", "status_code", "count", "tokens_in", "tokens_out")
MODULES = (
    "app.api",
    "app.core",
    "app.storage",
    "app.services",
    "app.integrations",
    "app.pipelines",
    "app.fetchers",
    "app.main",
    "scripts",
    "uvicorn",
    "httpx",
    "httpcore",
    "asyncio",
    "qdrant_client",
)
UNSAFE = re.compile(r"(?i)https?://|bearer\s|@|\b(?:\d{1,3}\.){3}\d{1,3}\b|[?#\r\n]")
LEVELS = {
    logging.DEBUG: "DEBUG",
    logging.INFO: "INFO",
    logging.WARNING: "WARNING",
    logging.ERROR: "ERROR",
    logging.CRITICAL: "CRITICAL",
}


class OperationalFormatter(logging.Formatter):
    def __init__(self, mode: str = "json") -> None:
        super().__init__()
        self.mode = mode

    def format(self, record: logging.LogRecord) -> str:
        # Never call getMessage(), formatException(), or stringify arbitrary extras.
        module = next(
            (
                m
                for m in MODULES
                if type(record.name) is str
                and (record.name == m or record.name.startswith(m + "."))
            ),
            "external",
        )
        event = record.__dict__.get("event")
        if type(event) is not str or event not in EVENTS:
            event = (
                "operation_failed"
                if record.levelno >= logging.ERROR
                else ("operation_warning" if record.levelno >= logging.WARNING else "operation")
            )
        data: dict[str, object] = dict(
            timestamp=datetime.fromtimestamp(record.created, UTC).isoformat(),
            level=LEVELS.get(record.levelno, "UNKNOWN"),
            module=module,
            event=event,
        )
        for name, value in (("request_id", request_id.get()), ("run_id", run_id.get())):
            if type(value) is str and re.fullmatch("[a-f0-9]{32}", value):
                data[name] = value
        for name in NUMERIC:
            number = record.__dict__.get(name)
            if (
                number is not None
                and type(number) in (int, float)
                and 0 <= number <= 1e15
                and math.isfinite(number)
            ):
                data[name] = number
        line = (
            json.dumps(data, allow_nan=False, separators=(",", ":"))
            if self.mode == "json"
            else (" ".join(f"{k}={v}" for k, v in data.items()))
        )
        if UNSAFE.search(line):
            return '{"event":"redacted"}' if self.mode == "json" else "event=redacted"
        return line


def initialize_logging() -> None:
    root = logging.getLogger()
    mode = os.getenv("LOG_FORMAT", "text").lower()
    if mode not in {"text", "json"}:
        raise ValueError("Invalid LOG_FORMAT")
    name = os.getenv("LOG_LEVEL", LEVELS[DEFAULT_LOG_LEVEL]).upper()
    if name not in LEVELS.values():
        raise ValueError("Invalid LOG_LEVEL")
    root.setLevel(name)
    if not root.handlers:
        root.addHandler(logging.StreamHandler())
    formatter = OperationalFormatter(mode)
    for handler in root.handlers:
        if type(handler) is logging.StreamHandler or isinstance(handler, logging.FileHandler):
            handler.setFormatter(formatter)
            handler.setLevel(name)
    for namespace in (
        "uvicorn",
        "uvicorn.error",
        "uvicorn.access",
        "httpx",
        "httpcore",
        "qdrant_client",
        "ollama",
        "groq",
        "cohere",
        "openai",
        "httpx._client",
    ):
        component = logging.getLogger(namespace)
        component.handlers.clear()
        component.propagate = True
    logging.captureWarnings(True)
    if mode == "json":
        # Suppress the interpreter's raw exception fallback on managed processes.
        def failed(*args: object) -> None:
            logging.getLogger("app.core").critical("failure", extra={"event": "operation_failed"})

        sys.excepthook = failed
        threading.excepthook = failed


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def shutdown_logging() -> None:
    root = logging.getLogger()
    for handler in root.handlers[:]:
        handler.close()
        root.removeHandler(handler)
