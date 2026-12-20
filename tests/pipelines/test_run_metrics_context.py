import json
import logging
from io import StringIO
from unittest.mock import Mock

from app.core.context import run_id
from app.core.logger import OperationalFormatter
from app.core.metrics import MetricsRegistry, active
from app.core.run_metrics import RunMetrics
from app.integrations.llm.provider_chain import LLMProviderChain
from app.integrations.llm.usage import current_request_usage
from app.services.llm_gateway.gateway import LLMGateway
from app.services.llm_gateway.models import LLMGatewayConfig, LLMRequest


def test_job_isolation_and_jsonl(tmp_path):
    sink = StringIO()
    handler = logging.StreamHandler(sink)
    handler.setFormatter(OperationalFormatter())
    logger = logging.getLogger("app.core.run_metrics")
    old = logger.level
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    try:
        for _ in range(2):
            run = RunMetrics.start("digest")
            with run.context():
                run.set(
                    digest_status="complete", error="S34_SECRET", processing={"token": "S34_SECRET"}
                )
                run.finish()
                run.save_jsonl(tmp_path / "batch")
                assert run_id.get() == run.run_id
            assert run_id.get() is None
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old)
    raw = (tmp_path / "batch").read_text()
    assert "S34_SECRET" not in raw + sink.getvalue()
    ids = [json.loads(line)["run_id"] for line in raw.splitlines()]
    assert len(set(ids)) == 2
    assert [json.loads(line)["run_id"] for line in sink.getvalue().splitlines()] == [
        ids[0],
        ids[0],
        ids[1],
        ids[1],
    ]


def test_direct_and_gateway_share_one_measurement_per_call():
    reg = MetricsRegistry()
    token = active.set(reg)
    try:

        def respond(prompt, **kwargs):
            current_request_usage().record(20, 4, 0)
            return "answer"

        provider = Mock()
        provider.chat.side_effect = respond
        chain = LLMProviderChain([provider])
        chain.chat("one")
        LLMGateway(chain, LLMGatewayConfig()).chat(LLMRequest(prompt="two"))
        data = reg.snapshot()["counters"]
        assert data["llm_requests_total"] == {"request_type=chat,status=success": 2}
        assert data["llm_tokens_total"] == {"direction=in": 40, "direction=out": 8}
    finally:
        active.reset(token)
