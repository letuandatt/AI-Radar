"""Prepare an isolated recovery tree. Never switch live volumes or resume traffic."""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from scripts.backup import checksum, schema, storage
from scripts.production_storage import integrity, tables, vectors
from scripts.restore import verify
from scripts.validate_deployment import COMPOSE, compose_env, output, require
from scripts.verify_deployment import body

LAYOUT = {
    "knowledge.db": "knowledge/knowledge.db",
    "scheduler.json": "state/scheduler.json",
    "history.json": "state/history.json",
    "processing.json": "state/processing.json",
    "source_status.json": "state/source_status.json",
    "run_metrics.jsonl": "metrics/run_metrics.jsonl",
    "vectors.snapshot": "vectors.snapshot",
}


def private(path):
    info = path.lstat()
    require(
        path.is_absolute()
        and path.resolve() == path
        and stat.S_ISREG(info.st_mode)
        and info.st_uid == os.geteuid()
        and info.st_nlink == 1
        and not info.st_mode & 0o077,
        "private file",
    )


def validate_destination(target):
    root = Path(os.environ["RADAR_RESTORE_ROOT"])
    require(
        root.is_absolute()
        and root.resolve() == root
        and root.is_dir()
        and root.stat().st_uid == os.geteuid()
        and not root.stat().st_mode & 0o077
        and target.parent == root
        and re.fullmatch("[A-Za-z0-9_-]+", target.name)
        and not target.is_symlink()
        and not target.exists(),
        "new isolated target required",
    )


def precheck(path, target):
    validate_destination(target)
    private(path)
    require(path.parent == target.parent, "control directory")
    plan = json.loads(path.read_text())
    name = plan["archive"]
    require(re.fullmatch(r"[a-zA-Z0-9_-]+\.tar", name), "archive")
    archive = path.with_name(name)
    private(archive)
    require(checksum(archive) == plan["sha256"], "approved archive")
    with archive.open("rb") as stream:
        data = verify(stream)
    require(
        data["release"]["sha"] == plan["release_sha"]
        and data["created"] == plan["created"]
        and datetime.fromisoformat(data["created"]).utcoffset() is not None,
        "source",
    )
    require(
        data["counts"]["knowledge_objects"] > 0
        and data["points"] > 0
        and 1 <= len(plan["sample_ids"]) <= 16
        and all(isinstance(v, str) and 0 < len(v) <= 128 for v in plan["sample_ids"]),
        "samples",
    )
    require(shutil.disk_usage(target.parent).free >= 2 * sum(data["files"].values()), "space")
    return archive, plan, data


def stage(archive, plan, data, directory):
    # All paths come from LAYOUT. Never apply archive metadata or extract links.
    with archive.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == plan["sha256"], "source drift")
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r|") as tar:
            for entry in tar:
                if entry.name not in LAYOUT:
                    continue
                require(entry.isfile() and entry.size == data["files"][entry.name], "entry")
                dest = directory / LAYOUT[entry.name]
                dest.parent.mkdir(exist_ok=True, mode=0o700)
                with dest.open("xb") as out:
                    shutil.copyfileobj(tar.extractfile(entry), out)
                    out.flush()
                    os.fsync(out.fileno())
        stream.seek(0)
        require(hashlib.file_digest(stream, "sha256").hexdigest() == plan["sha256"], "changed")
    path = directory / LAYOUT["knowledge.db"]
    require(schema(path) == data["schema"], "schema")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        require(integrity(db) and tables(db), "sqlite")
        for table in ("knowledge_objects", "accounts", "account_feedback", "user_feedback"):
            count = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            require(count == data["counts"][table], "row count")
        for uid in plan["sample_ids"]:
            require(
                db.execute(
                    "SELECT 1 FROM knowledge_objects WHERE id=? AND deleted_at IS NULL", (uid,)
                ).fetchone(),
                "sample",
            )
        epoch = db.execute("SELECT session_epoch FROM identity_state").fetchone()[0]
    subprocess.run(
        [sys.executable, "-m", "scripts.manage_accounts", "invalidate-restored"],
        check=True,
        timeout=90,
        capture_output=True,
        env=dict(os.environ, SQLITE_PATH=str(path)),
    )
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        require(
            db.execute("SELECT session_epoch FROM identity_state").fetchone()[0] == epoch + 1
            and not db.execute("SELECT 1 FROM web_sessions").fetchone()
            and not db.execute("SELECT 1 FROM account_challenges").fetchone()
            and integrity(db),
            "invalidated",
        )


def recover_vectors(client, data, plan, snapshot):
    route = "/collections/" + data["collection"]
    require(body(client.get("/"))["version"] == data["qdrant"], "version")
    require(client.get(route).status_code == 404, "target collection must be absent")
    digest = checksum(snapshot)
    url = os.getenv("RADAR_RESTORE_SNAPSHOT_URL")
    if url:
        parsed = urlsplit(url)
        require(
            parsed.scheme == "https"
            and parsed.hostname
            and not parsed.username
            and not parsed.password
            and not parsed.query
            and not parsed.fragment
            and url == plan.get("approved_snapshot_url"),
            "approved snapshot",
        )
        response = client.put(
            route + "/snapshots/recover",
            params={"wait": "true"},
            json=dict(location=url, priority="snapshot", checksum=digest),
        )
    else:
        with snapshot.open("rb") as stream:
            response = client.post(
                route + "/snapshots/upload",
                params=dict(wait="true", priority="snapshot", checksum=digest),
                files={"snapshot": ("vectors.snapshot", stream, "application/octet-stream")},
            )
    require(body(response)["result"] is True, "snapshot")
    for _ in range(20):
        if body(client.get(route))["result"]["status"] == "green":
            break
        time.sleep(0.5)
    require(
        vectors(
            client,
            data["collection"],
            data["embedding"]["dimensions"],
            data["points"],
            plan["sample_ids"],
        ),
        "sample mismatch",
    )


def quiesce(stop):
    require(os.getenv("RADAR_ISOLATED") == "yes", "isolation")
    require(
        os.getenv("RADAR_WRITERS_STOPPED") == "yes"
        and os.getenv("ACQUISITION_SCHEDULE_ENABLED", "false") == "false"
        and os.getenv("NOTIFICATION_ENABLED_CHANNELS", "[]") == "[]"
        and all(
            os.getenv(k, "false") == "false"
            for k in (
                "WEB_ACCOUNT_MAIL_ENABLED",
                "WEB_REGISTRATION_ENABLED",
                "WEB_EMAIL_CALLBACKS_ENABLED",
                "ZALO_WEBHOOK_ENABLED",
                "ACQUISITION_RUN_ON_STARTUP",
                "DIGEST_ENABLED",
                "MCP_ENABLED",
            )
        ),
        "unsafe recovery",
    )
    if stop:
        env = compose_env()
        output(*COMPOSE, "stop", "proxy", "app", env=env, timeout=120)
        require(
            not output(
                *COMPOSE, "ps", "--status", "running", "-q", "app", "proxy", env=env, timeout=15
            ),
            "running",
        )


def execute(path, target, stop):
    from contextlib import nullcontext

    from scripts.deploy import maintenance

    archive, plan, data = precheck(path, target)
    with maintenance() if stop else nullcontext():
        return restore_locked(target, stop, archive, plan, data)


def restore_locked(target, stop, archive, plan, data):
    import fcntl

    # Serialize restores on this private destination. Backup rotation uses the
    # host deployment lock, and cannot touch this independent decrypted copy.
    fd = os.open(target.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        validate_destination(target)
        quiesce(stop)
        config, connection = storage()
        with connection, tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            require(
                data["collection"] == config.qdrant_collection
                and data["embedding"]["provider"] == config.embedding_provider_type
                and data["embedding"]["dimensions"]
                == (1024 if config.embedding_provider_type == "cohere" else 768),
                "embedding",
            )
            root = Path(tmp)
            stage(archive, plan, data, root)
            recover_vectors(connection, data, plan, root / "vectors.snapshot")
            (root / "vectors.snapshot").unlink()
            for name in ("search", "metrics", "state", "backups"):
                (root / name).mkdir(mode=0o700, exist_ok=True)
            validate_destination(target)
            root.rename(target)
    finally:
        os.close(fd)
    return data
