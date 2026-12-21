from fastapi.testclient import TestClient

from app.api.factory import create_app
from tests.api.test_route_permissions import account_app, browser
from tests.api.test_web_sessions import ORIGIN

PATH = "/api/v1/metrics"


def test_metrics_admin_only(tmp_path):
    app = account_app(None, tmp_path / "db")
    assert browser(app).get(PATH).status_code == 401
    assert browser(app, "alice").get(PATH).status_code == 403
    admin = browser(app, "admin")
    response = admin.get(PATH)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json()["scope"] == "process"
    assert admin.get(PATH).json()["counters"] == response.json()["counters"]
    app.state.metrics_enabled = False
    assert admin.get(PATH).status_code == 404
    assert app.openapi()["paths"][PATH]["get"]["operationId"] == "getMetrics"


def test_no_legacy_metrics():
    assert TestClient(create_app(), base_url=ORIGIN).get(PATH).status_code == 404
