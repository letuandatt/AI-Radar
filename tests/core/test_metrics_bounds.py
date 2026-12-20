import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest

from app.core.metrics import BUCKETS, SCHEMA, MetricsRegistry


def test_bounds_and_numeric_values():
    registry = MetricsRegistry(max_series=2)
    for value in (-1, float("inf"), float("nan"), True):
        registry.increment("llm_tokens_total", {"direction": "in"}, value)
        registry.observe("pipeline_duration_seconds", value, {"kind": "digest"})
    assert not registry.snapshot()["histograms"] and not registry.snapshot()["counters"]
    with pytest.raises(ValueError):
        registry.increment("private")
    for value in [0, *BUCKETS, 11]:
        registry.observe("pipeline_duration_seconds", value, {"kind": "digest"})
    for method in ("keyword", "hybrid", "vector", "private@example.org"):
        registry.increment("retrieval_requests_total", {"status": "success", "method": method})
    result = registry.snapshot()
    assert datetime.fromisoformat(result["generated_at"]).utcoffset().total_seconds() == 0
    assert len(result["counters"]["retrieval_requests_total"]) == 2
    hist = result["histograms"]["pipeline_duration_seconds"]["kind=digest"]
    assert list(hist["buckets"].values()) == list(range(2, 11))
    assert hist["overflow"] == 1 and hist["count"] == 11
    assert hist["sum"] == pytest.approx(sum(BUCKETS) + 11)
    assert "private" not in json.dumps(result, allow_nan=False)
    for _, fields in SCHEMA.values():
        assert len(fields) <= 6
        for values in fields.values():
            assert all(len(v) <= 64 for v in values)


def test_concurrent_snapshots():
    reg = MetricsRegistry()

    def writer(i):
        for _ in range(250):
            reg.increment("llm_tokens_total", dict(direction="in"))
            reg.observe("retrieval_duration_seconds", 0.25, dict(method="keyword"))
        return reg.snapshot()

    with ThreadPoolExecutor(max_workers=8) as pool:
        for data in pool.map(writer, range(16)):
            h = data["histograms"]["retrieval_duration_seconds"]["method=keyword"]
            assert h["buckets"]["0.25"] == h["count"] == 4 * h["sum"]
    assert reg.snapshot()["counters"]["llm_tokens_total"] == {"direction=in": 4000}


def test_no_external_replay(tmp_path):
    path = tmp_path / "batch.jsonl"
    for payload in (b'{"kind":"digest"}\n' * 2, b"partial", b""):
        path.write_bytes(payload)
        snapshot = MetricsRegistry().snapshot()
        assert snapshot["scope"] == "process" and "pipeline_runs_total" not in snapshot["counters"]
        path.unlink()
