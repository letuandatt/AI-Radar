import sys
from datetime import datetime, time

import httpx

from app.core.scheduler import Job, Scheduler
from scripts import verify_production as verify
from tests.deployment.test_production_matrix import plan as plan
from tests.deployment.test_validate_deployment import production as production


def test_public_uses_get_only(plan, monkeypatch, capsys):
    seen = []

    def send(req):
        seen.append(req.url.path)
        assert req.method == "GET"
        if req.url.path == "/":
            return httpx.Response(
                200,
                text='<script src="/assets/test.js"></script>',
                headers={"Content-Type": "text/html"},
            )
        if req.url.path.startswith("/assets/"):
            return httpx.Response(200, text="ok", headers={"Content-Type": "text/javascript"})
        if req.url.path.endswith("/health"):
            return httpx.Response(200, json={"status": "ok"})
        if req.url.path.endswith("/ready"):
            return httpx.Response(200, json={"status": "ready"})
        return httpx.Response(404, text="private-marker")

    monkeypatch.setattr(
        verify,
        "client",
        lambda *a: httpx.Client(
            base_url="https://news.example.org", transport=httpx.MockTransport(send)
        ),
    )
    monkeypatch.setattr(
        sys, "argv", ["verify", "--manifest", str(plan), "--base-url", "https://news.example.org"]
    )
    assert verify.main() == 1
    assert len(seen) == 5 and not any("auth" in path for path in seen)
    assert "private-marker" not in capsys.readouterr().out


def test_schedule_survives_idle_cycle_and_restart(tmp_path):
    events = []
    now = datetime(2026, 12, 20, 4)
    for tick in (now.replace(hour=2), now, now.replace(hour=5)):
        scheduler = Scheduler(tmp_path / "scheduler.json")
        scheduler.initialize()
        scheduler.register_job(Job("acquisition_pipeline", lambda: events.append("batch"), time(3)))
        for job in scheduler.get_due_jobs(tick):
            scheduler.mark_run(job.job_id, tick)
            job.func()
            scheduler.mark_success(job.job_id, tick)
    assert events == ["batch"]
