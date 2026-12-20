from unittest.mock import Mock

from app.services.ops.health import HealthService, Probe
from tests.api.test_route_permissions import account_app, browser


def test_critical_failure_and_recovery(tmp_path):
    app = account_app(None, tmp_path / "db")
    check = Mock(side_effect=[True, False, True])
    monitor = app.state.health = HealthService([Probe("qdrant", True, check)])
    c = browser(app)
    admin = browser(app, "admin")
    for count, status in enumerate(("ready", "unavailable", "ready"), 1):
        monitor.refresh()
        for _ in range(5):
            response = c.get("/api/v1/ready")
            assert response.status_code == (503 if count == 2 else 200)
            assert response.json() == {"status": status}
            assert c.get("/api/v1/health").status_code == 200
        assert admin.get("/api/v1/admin/readiness").json()["status"] == status
        assert check.call_count == count
    schema = app.openapi()["paths"]["/api/v1/ready"]["get"]["responses"]
    assert schema["503"]["content"] == schema["200"]["content"]
