import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time
from unittest.mock import Mock

import httpx
import pytest

from app.core.metrics import MetricsRegistry
from app.services.ops.health import (
    HealthService,
    Probe,
    identity_ready,
    qdrant_ready,
    scheduled,
    writable,
)
from app.services.repository.config import RepositoryConfig


def test_single_worker_and_stale_snapshot():
    entered = threading.Event()
    release = threading.Event()

    def slow():
        entered.set()
        release.wait(timeout=4)
        return True

    probe = Mock(side_effect=slow)
    service = HealthService([Probe("sqlite", True, probe)])
    service.start()
    try:
        assert entered.wait(timeout=2)

        def request(_):
            service.refresh()
            return service.report().status

        with ThreadPoolExecutor(max_workers=12) as pool:
            assert set(pool.map(request, range(100))) == {"unavailable"}
        assert probe.call_count == 1
    finally:
        release.set()
        service.stop()
    assert not service._worker.is_alive()


@pytest.mark.parametrize("status", [401, 403, 404, 503])
def test_storage_errors(monkeypatch, status):
    def fetch(url, **opts):
        assert opts["headers"] == {"api-key": "fake"} and opts["timeout"].read <= 2
        assert "fake" not in url and not opts["follow_redirects"]
        return httpx.Response(status, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", fetch)
    config = RepositoryConfig(qdrant_url="https://qdrant:6333", qdrant_api_key="fake")
    service = HealthService([Probe("qdrant", True, lambda: qdrant_ready(config))])
    service.refresh()
    assert service.report().status == "unavailable"


def test_schema_and_write_failure(tmp_path, monkeypatch):
    db = tmp_path / "db"
    with sqlite3.connect(db) as connection:
        connection.execute("CREATE TABLE unrelated (id INTEGER)")
    assert writable({tmp_path})
    assert list(tmp_path.iterdir()) == [db]
    monkeypatch.setattr("tempfile.TemporaryFile", Mock(side_effect=PermissionError("private")))
    service = HealthService(
        [
            Probe("storage", True, lambda: writable({tmp_path})),
            Probe("identity", True, lambda: identity_ready(db, MetricsRegistry())),
        ]
    )
    service.refresh()
    assert all(not c.healthy for c in service.report().checks)
    assert "private" not in service.report().model_dump_json()


def test_scheduler_start_without_success_is_not_fresh(tmp_path):
    path = tmp_path / "state"
    data = {
        "acquisition_pipeline": "2026-12-20",
        "acquisition_pipeline:success": "2026-12-19T03:30:00",
    }
    path.write_text(json.dumps(data))
    assert not scheduled(path, time(3, 30), datetime(2026, 12, 20, 5))
    assert json.loads(path.read_text()) == data
    data["acquisition_pipeline:success"] = "2026-12-20T03:33:00"
    path.write_text(json.dumps(data))
    assert scheduled(path, time(3, 30), datetime(2026, 12, 20, 5))


def test_separate_transactional_and_outbound_channels():
    from types import SimpleNamespace

    from app.services.ops.health import channel_probes

    web = SimpleNamespace(account_mail_enabled=True, email_callbacks_enabled=False)
    settings = SimpleNamespace(
        notification=SimpleNamespace(enabled_channels=["zalo"]), zalo_webhook_enabled=False
    )
    config = SimpleNamespace(email_configured=False, zalo_configured=True)

    def run():
        service = HealthService(
            [
                Probe("storage", True, lambda: True),
                *channel_probes(settings, web, config, None, None),
            ]
        )
        service.refresh()
        return [c.reason for c in service.report().checks[1:]]

    assert run() == ["ok", "ok"]
    settings.notification.enabled_channels.append("email")
    assert run() == ["failed", "ok"]
    settings.zalo_webhook_enabled = True
    assert run() == ["failed", "failed"]
    settings.zalo_webhook_enabled = False
    settings.notification.enabled_channels.clear()
    web.account_mail_enabled = False
    assert run() == ["disabled", "disabled"]
