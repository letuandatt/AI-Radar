import asyncio
import re
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.api.factory import create_app
from app.api.middleware import Monitoring
from app.core.context import request_id
from app.core.metrics import MetricsRegistry


def test_correlations_are_server_owned():
    app = create_app()

    def one(_):
        with TestClient(app, base_url="http://localhost") as c:
            r = c.get("/api/v1/health", headers={"X-Request-ID": "a" * 32})
            value = r.headers["x-request-id"]
            assert value != "a" * 32 and re.fullmatch("[a-f0-9]{32}", value)
            return value

    with ThreadPoolExecutor(max_workers=6) as workers:
        assert len(set(workers.map(one, range(18)))) == 18


async def test_cancelled_stream_releases_id():
    async def cancel(scope, receive, send):
        assert request_id.get() == scope["state"]["request_id"]
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await Monitoring(cancel, MetricsRegistry())(
            {"type": "http", "method": "GET", "path": "/private"}, None, None
        )
    assert request_id.get() is None
