import json
import sqlite3
from unittest.mock import Mock

import pytest

from app.core.metrics import MetricsRegistry, active
from app.services.identity.registration import Registration
from app.services.llm_gateway.gateway import LLMGateway
from app.services.llm_gateway.models import LLMGatewayConfig, LLMRequest
from app.services.notification.config import NotificationConfig
from app.services.notification.models import NotificationMessage
from app.services.notification.service import NotificationService
from app.services.retrieval.retrieval_service import RetrievalService
from app.storage.knowledge.identity_store import IdentityStore


def test_business_counts_once(tmp_path, monkeypatch):
    reg = MetricsRegistry()
    token = active.set(reg)
    try:
        chain = Mock()
        chain.chat.side_effect = ["private output", TimeoutError("private")]
        llm = LLMGateway(chain, LLMGatewayConfig())
        req = LLMRequest(prompt="private text")
        usage = llm.chat(req).usage
        with pytest.raises(TimeoutError):
            llm.chat(req)
        retrieval = Mock()
        retrieval._validate_query.side_effect = ValueError("private")
        with pytest.raises(ValueError):
            RetrievalService.search(retrieval, "private", method="keyword")
        service = NotificationService({}, NotificationConfig(enabled_channels=["log"]), Mock())
        result = service.send(
            NotificationMessage(kind="system", subject="private", markdown="private")
        )
        store = IdentityStore(tmp_path / "db")
        store.prepare()
        sender = Mock()
        monkeypatch.setattr("app.services.identity.registration.allowed", lambda *_: False)
        Registration(store, b"x" * 32, sender).dispatch("private@example.org")
        sender.assert_not_called()
        with sqlite3.connect(":memory:") as db, pytest.raises(sqlite3.Error):
            store.audit(db, 1, "private", None)
        counters = reg.snapshot()["counters"]
        assert counters["llm_tokens_total"] == {
            "direction=in": usage.tokens_in,
            "direction=out": usage.tokens_out,
        }
        assert counters["llm_requests_total"] == {
            "request_type=chat,status=success": 1,
            "request_type=chat,status=timeout": 1,
        }
        assert counters["retrieval_requests_total"] == {"method=keyword,status=failed": 1}
        assert counters["notification_deliveries_total"] == {
            f"channel=log,status={result[0].status}": 1
        }
        assert counters["account_mail_total"] == {"outcome=blocked,purpose=register": 1}
        assert counters["security_audit_failures_total"] == {"operation=write": 1}
        assert "private" not in json.dumps(reg.snapshot()) and chain.chat.call_count == 2
    finally:
        active.reset(token)
