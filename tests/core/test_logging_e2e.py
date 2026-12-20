import json
import logging
from logging.handlers import RotatingFileHandler

from app.core.logger import OperationalFormatter
from tests.api.test_route_permissions import account_app, browser


def test_rotation_with_private_requests(tmp_path):
    app = account_app(None, tmp_path / "db")
    c = browser(app)
    root = logging.getLogger()
    prev = root.level
    handler = RotatingFileHandler(tmp_path / "ops.log", maxBytes=550, backupCount=12)
    handler.setFormatter(OperationalFormatter())
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    marker = "S34_SECRET"
    try:
        c.cookies.set("private", marker)
        for path in (
            "v1/auth/login",
            "v1/auth/reset-password",
            "webhook/brevo",
            "email/unsubscribe",
            "v1/auth/verify-email",
        ):
            c.post(
                "/api/" + path,
                json={"password": marker, "token": marker},
                headers={"Authorization": "Bearer " + marker, "X-Request-ID": marker},
            )
        c.get("/api/email/unsubscribe?token=" + marker)
        logging.getLogger("httpx").error("mail to %s@example.org\nheader=%s", marker, marker)
    finally:
        root.removeHandler(handler)
        handler.close()
        root.setLevel(prev)
    paths = list(tmp_path.glob("ops.log*"))
    assert len(paths) > 1
    events = []
    for path in paths:
        for line in path.read_text().splitlines():
            assert marker not in line and "example.org" not in line
            row = json.loads(line)
            assert set(row) <= {
                "timestamp",
                "level",
                "module",
                "event",
                "request_id",
                "run_id",
                "duration_ms",
                "status_code",
            }
            events.append(row)
    assert any("request_id" in row for row in events)
