import json
import logging
from datetime import datetime

from app.core.logger import OperationalFormatter


class Forbidden:
    def __str__(self):
        raise AssertionError("untrusted payload evaluated")


def test_allowlist_does_not_render_objects():
    record = logging.LogRecord("app.api.private", logging.INFO, "private", 1, Forbidden(), (), None)
    record.event = "request_complete"
    record.duration_ms = 1.7
    record.payload = Forbidden()
    record.status_code = Forbidden()
    result = json.loads(OperationalFormatter().format(record))
    assert result["module"] == "app.api" and result["duration_ms"] == 1.7
    assert datetime.fromisoformat(result["timestamp"]).utcoffset().total_seconds() == 0
    assert set(result) == {"timestamp", "level", "module", "event", "duration_ms"}
