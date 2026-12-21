from unittest.mock import Mock

import httpx
import pytest

from scripts.production_report import Report
from scripts.verify_production import chat, probe, search


@pytest.mark.parametrize("status", [200, 301, 401, 403, 429, 500, 503])
def test_wrong_type_or_error(status):
    with httpx.Client(
        base_url="https://local",
        transport=httpx.MockTransport(lambda r: httpx.Response(status, text='{"status":"ok"}')),
    ) as c:
        r = Report("public")
        assert not probe(c, r, "health", "ok", False)
        assert r.finish() == 1


def test_retry_only_on_deploy(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda *_: None)
    replies = [httpx.Response(503), httpx.Response(200, json={"status": "ready"})]
    with httpx.Client(
        base_url="https://local", transport=httpx.MockTransport(lambda r: replies.pop(0))
    ) as c:
        report = Report("public")
        assert probe(c, report, "ready", "ready", True)
        entry = report.data["checks"][0]
        assert (
            entry["first_status"] == 503 and entry["final_status"] == 200 and entry["attempts"] == 2
        )


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(500),
        httpx.Response(429),
        httpx.Response(200, json={"grounded": "yes"}),
        httpx.ReadTimeout("example"),
    ],
)
def test_chat_never_retries(reply):
    c = Mock()
    c.get.return_value = httpx.Response(200, json={"used": 0, "limit": 1})
    c.post.side_effect = [reply]
    report = Report("synthetic")
    report.check("chat", lambda: chat(c, {"query": "safe"}))
    assert report.finish() == 1 and c.post.call_count == 1


@pytest.mark.parametrize("hits", [[], [{"knowledge_id": "private"}]])
def test_scope(hits):
    c = Mock()
    c.post.return_value = httpx.Response(200, json={"method": "hybrid", "results": hits})
    with pytest.raises(ValueError):
        search(c, dict(query="q", public_id="approved"), "hybrid")
