"""Two sessions and the bootstrap owner share articles, never preferences or scores."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from app.services.feedback.migration import IdentityStore, migrate
from app.services.feedback.models import FeedbackRequest
from app.services.feedback.service import FeedbackService
from app.services.importance.config import ImportanceConfig
from app.services.importance.scorer import ImportanceScorer
from tests.api.test_public_content import PUBLIC
from tests.api.test_route_permissions import account_app, browser
from tests.api.test_routes import bound as bound
from tests.services.feedback.test_service import wired as wired

PATH = "/api/v1/knowledge/0/feedback"
PREF = "/api/v1/feedback/preferences"


def test_distinct_accounts(bound, tmp_path):
    service = FeedbackService(bound.browse.access)
    app = account_app(
        replace(bound, feedback=service), tmp_path / "private.db", public_sources=PUBLIC
    )
    store = app.state.identity
    scorer = ImportanceScorer(bound.browse.access, None, ImportanceConfig(llm_top_n=0))
    score = scorer.score_batch(["0"])[0]
    high = score.model_copy(
        update=dict(
            rule_score=0.95,
            final_score=0.95,
            components=dict.fromkeys(score.components, 0.95),
            component_status=dict.fromkeys(score.components, "observed"),
        )
    )
    bound.browse.access.save_importance_scores([high])
    old = service.record_feedback("0", FeedbackRequest(rating="useful"))
    assert old.adjusted_score == 1
    with store.connection() as db:
        owner = db.execute("SELECT owner_id FROM identity_state").fetchone()[0]
    report = migrate(store, owner)
    assert report.rows == report.scores == 1
    backup = tmp_path / "old.db"
    assert migrate(store, owner, backup=backup).activated
    with IdentityStore(backup).connection() as db:
        assert db.execute("SELECT rating FROM user_feedback").fetchone()[0] == "useful"
        assert db.execute("SELECT final_score FROM importance_scores").fetchone()[0] == 1
    with pytest.raises(RuntimeError):
        service.record_feedback("0", FeedbackRequest(rating=None))
    a, b, admin = [browser(app, x) for x in ("alice", "bob", "admin")]
    assert browser(app).get(PATH).status_code == 401
    assert a.get(PATH).json()["rating"] is None
    assert admin.get(PATH).json() == old.model_dump(mode="json")
    assert a.put(PATH, json=dict(account_id=owner, rating="useful")).status_code == 422
    assert a.put(PATH.replace("/0/", "/3/"), json=dict(rating="useful")).status_code == 404

    def vote(api, rating):
        return api.put(PATH, json=dict(rating=rating)).json()

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(vote, [a, b], ["useful", "not_useful"])
    assert first["adjusted_score"] == 1 and second["adjusted_score"] == pytest.approx(0.85)
    assert vote(a, "useful") == first
    assert migrate(store, owner, backup=backup).activated
    bound.browse.access.save_importance_scores([high])
    with store.connection() as db:
        row = db.execute(
            "SELECT final_score,json_extract(payload_json,'$.final_score') FROM importance_scores"
        ).fetchone()
        assert tuple(row) == (0.95, 0.95)
    assert vote(a, None)["adjusted_score"] == 0.95
    assert b.get(PATH).json() == second
    assert b.get(PREF).json()["rated_items"] == 1
    assert a.get(PREF).json()["rated_items"] == 0
    assert admin.get(PREF).json()["rated_items"] == 1
    assert (
        a.put(PATH.replace("/0/", "/1/"), json=dict(rating="useful")).json()["adjusted_score"]
        is None
    )
    app.state.web_config.public_sources = []
    assert b.get(PREF).json()["rated_items"] == 0
    assert b.get(PATH).status_code == 404
    with store.connection(write=True) as db:
        db.execute("UPDATE knowledge_objects SET deleted_at='now' WHERE id='0'")
    assert admin.get(PREF).json()["rated_items"] == 0


def test_rollback(wired, tmp_path):
    _, _, service, scorer = wired
    store = IdentityStore(tmp_path / "feedback.db")
    owner = store.bootstrap("owner@example.org", "unused", 1)
    scorer.score_batch(["ko-0"])
    service.record_feedback("ko-0", FeedbackRequest(rating="useful"))
    with pytest.raises(ValueError):
        migrate(store, "wrong")
    with store.connection(write=True) as db:
        db.execute("""CREATE TRIGGER fail BEFORE UPDATE ON identity_state
            BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        migrate(store, owner, backup=tmp_path / "old.db")
    with store.connection(write=True) as db:
        assert not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='account_feedback'"
        ).fetchone()
        assert db.execute("SELECT rating FROM user_feedback").fetchone()[0] == "useful"
        db.execute("UPDATE importance_scores SET payload_json='broken'")
    assert migrate(store, owner).invalid == 1
    with pytest.raises(ValueError):
        migrate(store, owner, backup=tmp_path / "broken.db")


def test_orphan_and_empty(wired, tmp_path):
    store = IdentityStore(tmp_path / "feedback.db")
    owner = store.bootstrap("owner@example.org", "unused", 1)
    with sqlite3.connect(store.path) as db:
        db.execute("INSERT INTO user_feedback VALUES('missing','useful','2026-01-02T00:00:00Z')")
    assert migrate(store, owner).missing == 1
    with store.connection(write=True) as db:
        db.execute("DELETE FROM user_feedback")
    report = migrate(store, owner, backup=tmp_path / "empty.db")
    assert report.activated and report.rows == 0
