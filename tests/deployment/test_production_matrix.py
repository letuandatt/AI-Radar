import json
import sqlite3
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from app.version import VERSION
from scripts import production_check as check
from scripts.backup import checksum
from scripts.production_report import Report, load_plan
from scripts.production_storage import database, disk, schedule, vectors
from tests.deployment.test_validate_deployment import production as production


@pytest.fixture
def plan(tmp_path, production):
    folder = tmp_path / ".deploy"
    folder.mkdir()
    path = folder / "release.json"
    config = tmp_path / ".env.production"
    config.write_text("".join(f"{k}={v}\n" for k, v in production.items()))
    config.chmod(0o600)
    path.write_text(
        json.dumps(
            dict(
                version="staging",
                sha="a" * 40,
                compose="2.40.0",
                images={
                    arch: dict(app="sha256:" + "a" * 64, proxy="sha256:" + "b" * 64)
                    for arch in ("amd64", "arm64")
                },
            )
        )
    )
    (folder / "verification.json").write_text(
        json.dumps(
            dict(
                sha="a" * 40,
                version=VERSION,
                public_id=str(uuid4()),
                internal_id=str(uuid4()),
                points=2,
                reserve_bytes=1024,
            )
        )
    )
    return path


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("WEB_CSRF_SECRET", "x"),
        ("WEB_DOCS_ENABLED", "true"),
        ("WEB_REGISTRATION_ENABLED", "true"),
        ("QDRANT_API_KEY", ""),
        ("WEB_PUBLIC_SOURCES", "[]"),
        ("WEB_ALLOWED_HOSTS", '["*"]'),
        ("LOG_FORMAT", "text"),
        ("METRICS_ENABLED", "false"),
        ("WEB_PUBLIC_ORIGIN", "https://other.invalid"),
        ("WEB_ACCOUNT_MAIL_ENABLED", "true"),
    ],
)
def test_invalid_settings(plan, production, key, value):
    production[key] = value
    (plan.parent.parent / ".env.production").write_text(
        "".join(f"{k}={v}\n" for k, v in production.items())
    )
    with pytest.raises(ValueError):
        load_plan(plan)


def test_offline_has_no_http_or_writes(plan, monkeypatch):
    def forbidden(*a, **k):
        pytest.fail("network during offline inspection")

    monkeypatch.setattr(httpx.Client, "send", forbidden)
    monkeypatch.setattr(check, "inspect_images", lambda *a: "container")
    monkeypatch.setattr(
        check,
        "collect",
        lambda cid, spec, online: (
            [dict(id="sqlite", critical=True, detail="ok", duration_ms=1, status="pass")]
            if not online
            else forbidden()
        ),
    )
    args = SimpleNamespace(
        manifest=plan, first_install=True, online=False, base_url=None, rehearsal_project=None
    )
    before = plan.read_bytes()
    report = Report("offline", True)
    check.run(args, report)
    assert report.finish() == 0 and before == plan.read_bytes()
    data = json.loads(plan.read_text())
    data["images"]["arm64"]["app"] = "latest"
    plan.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        load_plan(plan)


@pytest.mark.parametrize("age", [0, 7, 8, -1])
def test_backup_age_and_checksum(tmp_path, age):
    now = datetime.now(UTC)
    file = tmp_path / (now - timedelta(days=age)).strftime("radar-%Y%m%dT%H%M%S%fZ.gpg")
    file.write_bytes(b"sealed")
    spec = {"backup": {"name": file.name, "sha256": checksum(file)}}
    sums = file.with_suffix(".sha256")
    sums.write_text(checksum(file) + "  " + file.name + "\n")
    if age:
        with pytest.raises(ValueError):
            check.recent(tmp_path, spec, now)
        return
    assert check.recent(tmp_path, spec, now)
    file.write_bytes(b"damaged")
    assert not check.recent(tmp_path, spec, now)
    file.write_bytes(b"sealed")
    sums.unlink()
    with pytest.raises((ValueError, OSError)):
        check.recent(tmp_path, spec, now)


def test_missing_schema_disk_and_schedule(tmp_path):
    path = tmp_path / "file"
    r = Report("offline")
    with pytest.raises(ValueError):
        database(r, path, {}, [])
    assert not path.exists()
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE unrelated(id)")
    db.close()
    database(r, path, {}, [])
    disk(r, 5, 10, 100)
    assert {c["id"] for c in r.data["checks"] if c["status"] == "fail"} == {
        "sqlite_schema",
        "identity",
        "disk_space",
        "publication",
    }
    state = tmp_path / "schedule"
    state.write_text('{"acquisition_pipeline":"2026-12-20"}')
    assert schedule(state)


@pytest.mark.parametrize("code", [301, 401, 503, 0, 200])
def test_qdrant_matrix(code):
    def mock(req):
        if not code:
            raise httpx.ConnectTimeout("private")
        return httpx.Response(
            code,
            json={
                "result": dict(
                    config=dict(params=dict(vectors=dict(size=768))), status="green", points_count=2
                )
                if req.method == "GET"
                else [{"id": "a"}, {"id": "b"}]
            },
        )

    with httpx.Client(base_url="https://storage", transport=httpx.MockTransport(mock)) as c:
        r = Report("online")
        r.check("qdrant", lambda: vectors(c, "items", 768, 2, ["a", "b"]))
        assert r.finish() == int(code != 200)
        if code == 200:
            assert not vectors(c, "items", 768, 2, ["a", "c"])


@pytest.mark.parametrize("bad", [{"detail": "private_marker"}, {"status": "skipped"}])
def test_malformed_container_report_rejected(monkeypatch, bad):
    names = (
        "runtime_version database identity sqlite_integrity sqlite_schema publication "
        "storage_paths disk_space bm25 scheduler_state qdrant"
    ).split()
    checks = [
        dict(id=name, status="pass", critical=True, detail="ok", duration_ms=1) for name in names
    ]
    checks[-1].update(bad)
    monkeypatch.setattr(
        check.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=json.dumps(checks))
    )
    with pytest.raises(ValueError):
        check.collect("app", {}, True)
