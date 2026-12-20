import sqlite3
from unittest.mock import Mock

from app.services.ops.health import HealthService, Probe
from tests.api.test_route_permissions import account_app, browser


def test_public_probes_without_session(tmp_path, monkeypatch):
    app = account_app(None, tmp_path / "db")
    c = browser(app)
    calls = Mock(side_effect=sqlite3.OperationalError("secret"))
    monkeypatch.setattr(app.state.accounts.sessions, "current", calls)
    assert c.get("/api/v1/health").json() == {"status": "ok"}
    response = c.get("/api/v1/ready")
    assert response.status_code == 503 and response.json() == {"status": "unavailable"}
    calls.assert_not_called()
    assert c.get("/api/v1/health", headers={"Origin": "https://wrong.org"}).status_code == 403
    assert c.get("/api/v1/health/extra").status_code == 403
    assert c.get("/api/v1/admin/readiness").status_code == 503
    calls.assert_called_once()


def test_admin_diagnostics(tmp_path):
    app = account_app(None, tmp_path / "db")
    app.state.health = HealthService(
        [Probe("sqlite", True, lambda: True), Probe("bm25", False, lambda: False)]
    )
    app.state.health.refresh()
    path = "/api/v1/admin/readiness"
    assert browser(app).get(path).status_code == 401
    assert browser(app, "alice").get(path).status_code == 403
    admin = browser(app, "admin")
    assert admin.get(path).json()["checks"][1]["reason"] == "failed"
    assert admin.get("/api/v1/ready").json() == {"status": "degraded"}
    with app.state.identity.connection(write=True) as db:
        db.execute("UPDATE accounts SET role='user'")
    assert admin.get(path).status_code == 403
