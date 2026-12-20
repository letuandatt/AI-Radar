from app.core.metrics import MetricsRegistry, active
from app.core.run_metrics import RunMetrics


def test_snapshot_detached_and_pipeline_once():
    reg = MetricsRegistry()
    token = active.set(reg)
    try:
        run = RunMetrics.start("analysis")
        run.set(status="success")
        run.finish()
        run.finish()
        snap = reg.snapshot()
        assert snap["counters"]["pipeline_runs_total"] == {"kind=analysis,status=success": 1}
        snap["histograms"].clear()
        assert (
            reg.snapshot()["histograms"]["pipeline_duration_seconds"]["kind=analysis"]["count"] == 1
        )
    finally:
        active.reset(token)
