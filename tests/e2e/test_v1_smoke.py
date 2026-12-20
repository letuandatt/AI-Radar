"""Release 1.0 candidate, no external accounts, network or paid inference."""

import json
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from app.core.application import run_scheduled_cycle
from app.core.scheduler import Job, Scheduler
from app.services.ops.health import ReadinessReport
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore
from app.storage.search.bm25_index import BM25Document, BM25Index
from app.version import VERSION
from scripts.verify_production import mcp
from tests.api.test_route_permissions import account_app, browser
from tests.deployment.seed import seed
from tests.mcp.conftest import database as database
from tests.mcp.conftest import hybrid as hybrid
from tests.mcp.conftest import seeded as seeded


def test_candidate(tmp_path):
    app = account_app(None, tmp_path / "identity.db")
    web = Path("web")
    lock = json.loads((web / "package-lock.json").read_text())
    assert {
        VERSION,
        app.version,
        app.openapi()["info"]["version"],
        json.loads((web / "openapi.json").read_text())["info"]["version"],
        json.loads((web / "package.json").read_text())["version"],
        lock["version"],
        lock["packages"][""]["version"],
        ReadinessReport.model_fields["version"].default,
    } == {"1.0.0"}
    guest, user, admin = browser(app), browser(app, "bob"), browser(app, "admin")
    assert guest.get("/api/v1/health").json() == {"status": "ok"}
    for route in ("/api/v1/metrics", "/api/v1/admin/readiness"):
        assert [c.get(route).status_code for c in (guest, user, admin)] == [401, 403, 200]
    with app.state.identity.connection(write=True) as db:
        db.execute("UPDATE accounts SET role='user' WHERE role='admin'")
        db.execute("UPDATE accounts SET status='disabled' WHERE display_name='bob'")
    assert admin.get("/api/v1/metrics").status_code in (401, 403)
    assert user.get("/api/v1/me/quota").status_code == 401


async def test_scoped_local_tools(hybrid, monkeypatch):
    for k, v in dict(
        MCP_ENABLED="true",
        MCP_ALLOWED_SOURCE_NAMES='["news"]',
        SQLITE_PATH=hybrid.settings.sqlite_path,
        BM25_INDEX_PATH=hybrid.settings.bm25_index_path,
        QDRANT_URL=hybrid.settings.qdrant_url,
        EMBEDDING_PROVIDER="ollama",
    ).items():
        monkeypatch.setenv(k, str(v))
    assert await mcp(dict(query="entry", public_id=hybrid.item.id, internal_id="private"))


def test_idle_scheduled_batch_with_restart(tmp_path):
    db = tmp_path / "db"
    seed(db, tmp_path / "seed_state", "synthetic test fixture")
    state = tmp_path / "schedule"
    now = datetime(2026, 12, 20, 4)
    with closing(SQLiteKnowledgeStore(db)) as store:

        def batch():
            item = store.get_by_id("Public")
            records = [
                item.model_copy(
                    update=dict(
                        id=f"item{i}",
                        external_id=f"sample{i}",
                        content_hash=f"unique{i}",
                        source_url=f"https://example.org/{i}",
                        content_text=f"scheduled story {i}",
                    )
                )
                for i in range(600)
            ]
            before = store.count()
            started = time.monotonic()
            saved = store.save_objects(records)
            index = BM25Index(tmp_path / "test.pkl")
            assert (
                index.build([BM25Document(x.id, x.content_text, x.content_hash) for x in records])
                == 600
            )
            index.save()
            assert saved.created == 600 and index.search("scheduled")
            print(
                "S35 scheduled batch", before, store.count(), round(time.monotonic() - started, 3)
            )
            return True

        for hour, count in [(2, 0), (4, 1), (6, 0)]:
            scheduler = Scheduler(state)
            scheduler.initialize()
            scheduler.register_job(Job("acquisition_pipeline", batch, now.time()))
            assert len(run_scheduled_cycle(scheduler, now.replace(hour=hour))) == count
        assert store.count() == 602
        assert json.loads(state.read_text())["acquisition_pipeline:success"] == now.isoformat()


def test_observation_bounds_and_redaction(monkeypatch, capsys):
    import httpx

    from scripts import observe_release as obs

    clock = [0.0]
    monkeypatch.setattr(obs.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(obs.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    monkeypatch.setattr(obs, "load_plan", lambda *a: ({"sha": "a" * 40}, {}, {}))
    monkeypatch.setattr(obs, "inspect_images", lambda *a: None)
    monkeypatch.setattr(obs, "stats", lambda: {})
    monkeypatch.setattr(obs, "volumes", lambda: {"app": 100, "qdrant": 100})

    def serve(request):
        if clock[0] == 60:
            return httpx.Response(503, text="private-marker")
        status = "ready" if request.url.path.endswith("/ready") else "ok"
        return httpx.Response(200, json={"status": status})

    monkeypatch.setattr(
        obs,
        "client",
        lambda *a: httpx.Client(base_url="https://local", transport=httpx.MockTransport(serve)),
    )
    assert obs.monitor(2, None, None) == 1
    raw = capsys.readouterr().out
    assert "private-marker" not in raw
    rows = [json.loads(line) for line in raw.splitlines()]
    assert [r["ok"] for r in rows] == [True, False, True] and clock[0] == 120
    assert "volumes_kib" not in rows[1] and rows[1]["health_code"] == 503
