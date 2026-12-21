"""Server-owned correlation only. Never adopt inbound identifiers."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from threading import Thread
from uuid import uuid4

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
run_id: ContextVar[str | None] = ContextVar("run_id", default=None)


@contextmanager
def request_scope() -> Iterator[str]:
    value = uuid4().hex
    token = request_id.set(value)
    try:
        yield value
    finally:
        request_id.reset(token)


@contextmanager
def run_scope(value: str | None = None) -> Iterator[str]:
    value = value or uuid4().hex
    token = run_id.set(value)
    parent = request_id.set(None)
    try:
        yield value
    finally:
        request_id.reset(parent)
        run_id.reset(token)


def contextual_thread(target: Callable[[], None]) -> Thread:
    """For finite tasks. Persistent workers start with an empty context."""
    return Thread(target=copy_context().run, args=(target,))
