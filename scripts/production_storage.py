"""Read checks in the app container. No migrations, model calls or trial writes."""

import json
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

from scripts.production_report import Report
from scripts.validate_deployment import require
from scripts.verify_deployment import body


def integrity(db):
    return (
        db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        and not db.execute("PRAGMA foreign_key_check").fetchone()
    )


def tables(db):
    names = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    return {
        "knowledge_objects",
        "accounts",
        "account_feedback",
        "user_feedback",
        "identity_state",
        "web_sessions",
        "security_events",
        "security_changes",
        "chat_quota",
        "account_challenges",
        "identity_limits",
    } <= names


def owner(db):
    from app.storage.knowledge.identity_schema import VERSION

    return bool(
        db.execute(
            "SELECT 1 FROM identity_state i JOIN accounts a ON a.id=i.owner_id "
            "WHERE i.version=? AND i.activated_at IS NOT NULL AND a.role='admin' "
            "AND a.status='active' AND NOT EXISTS(SELECT 1 FROM user_feedback)",
            (VERSION,),
        ).fetchone()
    )


def publication(db, samples, sources):
    approved = {(s["source_type"], s["source_name"]) for s in sources}
    for key, visible in (("public_id", True), ("internal_id", False)):
        row = db.execute(
            "SELECT source_type,source_name FROM knowledge_objects "
            "WHERE id=? AND deleted_at IS NULL",
            (samples[key],),
        ).fetchone()
        require(row and (tuple(row) in approved) == visible, "source policy")
    return True


def database(report, path, samples, sources, online=False):
    require(path.is_file() and not path.is_symlink(), "missing database")
    require(not Path(str(path) + "-journal").exists(), "journal")
    wal = Path(str(path) + "-wal")
    live = wal.exists() and wal.stat().st_size > 0
    # An immutable connection must never silently miss uncheckpointed transactions.
    require(not live or (online and Path(str(path) + "-shm").is_file()), "checkpoint required")
    uri = path.resolve().as_uri() + "?mode=ro" + ("" if live else "&immutable=1")
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
        db.execute("BEGIN")
        for name, fn in [
            ("sqlite_integrity", integrity),
            ("sqlite_schema", tables),
            ("identity", owner),
        ]:
            report.check(name, lambda fn=fn: fn(db))
        report.check("publication", lambda: publication(db, samples, sources))
    return True


def vectors(client, collection, dim, count, ids):
    route = "/collections/" + collection
    data = body(client.get(route, timeout=15))["result"]
    require(
        data["config"]["params"]["vectors"]["size"] == dim
        and data["status"] == "green"
        and data["points_count"] == count
        and count > 0,
        "vectors",
    )
    result = body(
        client.post(
            route + "/points",
            json={"ids": ids, "with_payload": False, "with_vector": False},
            timeout=15,
        )
    )["result"]
    return bool(ids) and {r["id"] for r in result} == set(ids)


def qdrant(samples):
    from scripts.backup import storage

    config, connection = storage()
    with connection:
        return vectors(
            connection,
            config.qdrant_collection,
            1024 if config.embedding_provider_type == "cohere" else 768,
            samples["points"],
            [samples["public_id"], samples["internal_id"]],
        )


def index_ok(path):
    from app.storage.search.bm25_index import BM25Index

    return (
        path.is_file()
        and not path.is_symlink()
        and path.stat().st_uid == os.geteuid()
        and not path.stat().st_mode & 0o022
        and BM25Index(path).load() > 0
    )


def schedule(path):
    state = json.loads(path.read_text())
    datetime.fromisoformat(state["acquisition_pipeline"])
    return all(isinstance(k, str) and datetime.fromisoformat(v) for k, v in state.items())


def disk(report, free, needed, warning):
    report.check("disk_space", lambda: free >= needed > 0)
    if needed <= free < warning:
        report.record("disk_reserve", "warning", "low_space", False)


def inspect(spec, online):
    from app.api.config import WebConfig
    from app.config.settings import Settings
    from app.version import VERSION

    report = Report("storage")
    report.check("runtime_version", lambda: VERSION == spec["version"])
    settings = Settings(_env_file=None)
    WebConfig(_env_file=None)
    root = Path("/var/lib/ai-radar")
    db = settings.sqlite_path
    report.check(
        "storage_paths",
        lambda: (
            os.getuid() == 10001
            and db == root / "knowledge/knowledge.db"
            and all(
                p.resolve() == p
                and p.is_relative_to(root)
                and p.parent.stat().st_uid == 10001
                and os.access(p.parent, os.W_OK)
                for p in [
                    db,
                    settings.scheduler_state_path,
                    settings.run_metrics_path,
                    Path(os.environ["BM25_INDEX_PATH"]),
                ]
            )
        ),
    )
    disk(
        report,
        shutil.disk_usage(root).free,
        max(spec["reserve_bytes"], 2 * db.stat().st_size),
        spec.get("warn_bytes", 1024**3),
    )
    report.check(
        "database",
        lambda: database(report, db, spec, json.loads(os.environ["WEB_PUBLIC_SOURCES"]), online),
    )
    report.check("bm25", lambda: index_ok(Path(os.environ["BM25_INDEX_PATH"])), critical=False)
    if settings.acquisition_schedule_enabled:
        report.check(
            "scheduler_state", lambda: schedule(settings.scheduler_state_path), critical=False
        )
    else:
        report.record("scheduler_state", "disabled", "schedule_off", False)
    if online:
        report.check("qdrant", lambda: qdrant(spec))
    else:
        report.record("qdrant", "skipped", "offline", False)
    return report.data["checks"]


if __name__ == "__main__":
    try:
        print(json.dumps(inspect(**json.load(sys.stdin))))
    except Exception:
        raise SystemExit(1) from None
