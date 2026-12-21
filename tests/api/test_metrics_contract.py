import asyncio
import json
from uuid import uuid4

import pytest

from app.api.middleware import Monitoring
from app.core.metrics import MetricsRegistry
from tests.api.test_route_permissions import account_app, browser


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM web_sessions",
        "UPDATE accounts SET role='user'",
        "UPDATE accounts SET status='disabled'",
    ],
)
def test_live_permissions(tmp_path, sql):
    app = account_app(None, tmp_path / "db")
    admin = browser(app, "admin")
    assert admin.get("/api/v1/metrics").status_code == 200
    with app.state.identity.connection(write=True) as db:
        db.execute(sql)
    assert admin.get("/api/v1/metrics").status_code in (401, 403)


async def test_early_denials_and_cancellation():
    reg = MetricsRegistry()

    async def upstream(scope, receive, send):
        await send({"type": "http.response.start", "status": 429})
        raise asyncio.CancelledError

    async def emit(message):
        pass

    middleware = Monitoring(upstream, reg)
    for i in range(500):
        item = str(uuid4())
        path = ("/api/v1/knowledge/" if i % 2 else "/unknown/private/") + item
        with pytest.raises(asyncio.CancelledError):
            await middleware(
                {"type": "http", "path": path, "method": "GET", "query_string": b"token=private"},
                None,
                emit,
            )
    data = reg.snapshot()
    counts = data["counters"]["http_requests_total"]
    assert len(counts) == 2 and sum(counts.values()) == 500
    assert sum(data["counters"]["rate_limit_total"].values()) == 500
    assert "private" not in json.dumps(data) and item not in json.dumps(data)
