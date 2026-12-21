import io
import json
import logging

import pytest

from app.core.logger import OperationalFormatter


@pytest.mark.parametrize("mode", ["json", "text"])
def test_sdk_and_nested_exception(mode):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(OperationalFormatter(mode))
    logger = logging.Logger("httpx.marker@example.org")
    logger.addHandler(handler)
    try:
        try:
            raise ValueError("private-marker\nhttps://a/reset#token=private-marker")
        except ValueError as e:
            raise RuntimeError("private-marker") from e
    except RuntimeError:
        logger.exception(
            "Authorization: Bearer private-marker %s",
            "cookie=private-marker",
            extra={"event": "private-marker", "headers": {"password": "private-marker"}},
        )
    (line,) = stream.getvalue().splitlines()
    assert "marker" not in line and "Traceback" not in line
    if mode == "json":
        assert json.loads(line)["event"] == "operation_failed"
