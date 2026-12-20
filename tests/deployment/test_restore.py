import json
import sqlite3
import tarfile
from contextlib import closing
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from app.storage.knowledge.identity_store import IdentityStore
from scripts import recovery, restore
from scripts.backup import checksum, schema
from tests.deployment.seed import seed


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    src = tmp_path / "source"
    src.mkdir()
    db = src / "knowledge.db"
    seed(db, src / "scheduler.json", "test fixture password only")
    store = IdentityStore(db)
    store.prepare_quota()
    with store.connection(write=True) as con:
        con.execute(
            "INSERT INTO web_sessions SELECT 'stub',owner_id,1,0,0,0,1,NULL FROM identity_state"
        )
        counts = {
            t: con.execute("SELECT count(*) FROM " + t).fetchone()[0]
            for t in ("accounts", "user_feedback", "knowledge_objects", "account_feedback")
        }
    (src / "vectors.snapshot").write_bytes(b"fixture")
    release = dict(
        version="staging",
        sha="a" * 40,
        compose="2.40.0",
        images={
            arch: dict(app="sha256:" + "a" * 64, proxy="sha256:" + "b" * 64)
            for arch in ("amd64", "arm64")
        },
    )
    stamp = datetime.now(UTC).isoformat()
    data = dict(
        format=1,
        created=stamp,
        release=release,
        counts=counts,
        schema=schema(db),
        embedding=dict(provider="ollama", dimensions=768),
        points=2,
        collection="knowledge_objects",
        qdrant="1.19.1",
        files={f.name: f.stat().st_size for f in src.iterdir() if f.name in restore.FILES},
    )
    (src / "manifest.json").write_text(json.dumps(data))
    (src / "SHA256SUMS").write_text(
        "".join(
            f"{checksum(f)}  {f.name}\n"
            for f in sorted(src.iterdir())
            if f.name in restore.FILES | {"manifest.json"}
        )
    )
    root = tmp_path / "recovery"
    root.mkdir(mode=0o700)
    archive = root / "backup.tar"
    with tarfile.open(archive, "w") as tar:
        for f in src.iterdir():
            if f.name in restore.FILES | {"manifest.json", "SHA256SUMS"}:
                tar.add(f, arcname=f.name)
    manifest = root / "control.json"
    manifest.write_text(
        json.dumps(
            dict(
                archive=archive.name,
                sha256=checksum(archive),
                created=stamp,
                release_sha=release["sha"],
                sample_ids=["Public", "Internal"],
            )
        )
    )
    archive.chmod(0o600)
    manifest.chmod(0o600)
    monkeypatch.setenv("RADAR_RESTORE_ROOT", str(root))
    monkeypatch.setenv("RADAR_ISOLATED", "yes")
    monkeypatch.setenv("RADAR_WRITERS_STOPPED", "yes")
    target = root / "restored"
    monkeypatch.setattr(
        "sys.argv", ["restore", "--manifest", str(manifest), "--target", str(target)]
    )
    return manifest, target


def test_dry_default(bundle, monkeypatch):
    path, target = bundle
    before = {f.name: checksum(f) for f in path.parent.iterdir()}
    monkeypatch.setattr(recovery, "storage", lambda: pytest.fail("network"))
    monkeypatch.setattr(recovery, "quiesce", lambda stop: pytest.fail("stop"))
    assert restore.main() == 0 and not target.exists()
    assert {f.name: checksum(f) for f in path.parent.iterdir()} == before


@pytest.mark.parametrize(
    "condition", ["symlink", "exists", "escape", "checksum", "space", "writer", "schedule"]
)
def test_preconditions(bundle, monkeypatch, condition):
    path, target = bundle
    if condition == "symlink":
        target.symlink_to(path.parent)
    elif condition == "exists":
        target.mkdir()
    elif condition == "escape":
        target = path.parent / ".." / "other"
    elif condition == "checksum":
        (path.parent / "backup.tar").write_bytes(b"bad")
    elif condition == "space":
        monkeypatch.setattr(recovery.shutil, "disk_usage", lambda p: SimpleNamespace(free=0))
    elif condition == "writer":
        monkeypatch.delenv("RADAR_WRITERS_STOPPED")
    else:
        monkeypatch.setenv("ACQUISITION_SCHEDULE_ENABLED", "true")
    monkeypatch.setattr(recovery, "storage", lambda: pytest.fail("network"))
    with pytest.raises(ValueError):
        recovery.execute(path, target, False)


@pytest.mark.parametrize("state", ["fresh", "existing", "wrong-sample", "error"])
def test_recover_both_or_neither(bundle, monkeypatch, state):
    path, target = bundle
    calls = []

    def handle(r):
        calls.append(r)
        if r.url.path == "/":
            return httpx.Response(200, json={"version": "1.19.1"})
        if len(calls) == 2:
            return httpx.Response(404 if state != "existing" else 200)
        if r.url.path.endswith("upload"):
            assert r.url.params["priority"] == "snapshot" and b"fixture" in r.content
            return httpx.Response(500 if state == "error" else 200, json={"result": True})
        if r.url.path.endswith("points"):
            return httpx.Response(
                200,
                json={
                    "result": [
                        {"id": "Public"},
                        {"id": "Internal" if state != "wrong-sample" else "bad"},
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "result": dict(
                    status="green", points_count=2, config=dict(params=dict(vectors=dict(size=768)))
                )
            },
        )

    config = SimpleNamespace(
        qdrant_collection="knowledge_objects", embedding_provider_type="ollama"
    )
    monkeypatch.setattr(
        recovery,
        "storage",
        lambda: (
            config,
            httpx.Client(base_url="https://test", transport=httpx.MockTransport(handle)),
        ),
    )
    if state != "fresh":
        with pytest.raises(ValueError):
            recovery.execute(path, target, False)
        assert not target.exists()
        if state == "existing":
            assert all(r.method == "GET" for r in calls)
        return
    recovery.execute(path, target, False)
    with closing(sqlite3.connect(target / "knowledge/knowledge.db")) as db:
        assert db.execute("SELECT count(*) FROM web_sessions").fetchone() == (0,)
        assert db.execute("SELECT session_epoch FROM identity_state").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM accounts").fetchone() == (3,)
    assert (target / "state/scheduler.json").is_file()
    assert not (target / "vectors.snapshot").exists()


def test_unapproved_url_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("RADAR_RESTORE_SNAPSHOT_URL", "https://elsewhere.invalid/bad")
    c = Mock()
    c.get.side_effect = [httpx.Response(200, json={"version": "1.19.1"}), httpx.Response(404)]
    file = tmp_path / "snap"
    file.write_bytes(b"trial")
    with pytest.raises(ValueError):
        recovery.recover_vectors(c, dict(collection="knowledge_objects", qdrant="1.19.1"), {}, file)
    c.put.assert_not_called()


def test_incomplete_maintenance_never_stops_service(monkeypatch):
    monkeypatch.setenv("RADAR_ISOLATED", "yes")
    monkeypatch.delenv("RADAR_WRITERS_STOPPED", raising=False)
    monkeypatch.setattr(recovery, "compose_env", lambda: pytest.fail("premature compose"))
    with pytest.raises(ValueError):
        recovery.quiesce(True)
