import sqlite3

from app.storage.knowledge.identity_store import IdentityStore
from scripts.production_report import Report
from scripts.production_storage import database, disk
from tests.deployment.seed import seed


def test_database_readonly(tmp_path):
    path = tmp_path / "repo.db"
    seed(path, tmp_path / "state", "temporary fixture secret")
    IdentityStore(path).prepare_quota()
    before = path.read_bytes()
    files = set(tmp_path.iterdir())
    report = Report("offline", True)
    database(
        report,
        path,
        dict(public_id="Public", internal_id="Internal"),
        [dict(source_type="rss", source_name="Public")],
    )
    assert report.finish() == 0
    assert path.read_bytes() == before and set(tmp_path.iterdir()) == files
    with sqlite3.connect(path) as db:
        db.execute("UPDATE accounts SET status='disabled' WHERE role='admin'")
    db.close()
    database(report, path, {}, [])
    assert report.finish() == 1


def test_low_disk_warning():
    r = Report("offline")
    disk(r, 50, 30, 100)
    assert not r.finish()
    r.strict = True
    assert r.finish()
