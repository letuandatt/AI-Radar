"""Approval, invalidation and history use immutable snapshots of real digest records."""

import pytest

from app.models.read_scope import ReadScope
from app.services.identity.reviews import approve, reviewed, snapshot
from app.services.intelligence.models import ContentBlock
from tests.api.test_route_permissions import account_app, browser
from tests.services.digest.test_generator import DAY
from tests.services.digest.test_generator import digest_env as digest_env
from tests.services.intelligence.conftest import environment as environment
from tests.services.intelligence.test_refiner import prepared as prepared
from tests.services.intelligence.test_refiner import rebuild


def test_approval(digest_env, tmp_path):
    _, _, _, generator, _ = digest_env
    digest = generator.generate(DAY)
    app = account_app(
        None, tmp_path / "knowledge.db", public_sources=[dict(source_type="rss", source_name="a")]
    )
    store = app.state.identity
    api = browser(app)
    scope = ReadScope(frozenset({("rss", "a")}))
    with store.connection(write=True) as db:
        admin = db.execute("SELECT owner_id FROM identity_state").fetchone()[0]
        with pytest.raises(ValueError):
            snapshot(db, DAY, scope)
        trends = digest.intelligence.sections[1]
        trends.blocks = [ContentBlock(kind="notice", text="No trends", block_id="notice")]
        digest.intelligence = rebuild(digest.intelligence)
        db.execute("UPDATE daily_digests SET payload_json=?", (digest.model_dump_json(),))
        preview = snapshot(db, DAY, scope)
    root = "/api/v1/digest"
    assert api.get(root + "/latest").status_code == 404
    with pytest.raises(ValueError):
        approve(store, DAY, scope, admin, "wrong")
    approve(store, DAY, scope, admin, preview.fingerprint)
    with store.connection(write=True) as db:
        db.execute("""INSERT INTO daily_digests SELECT 'private','2026-10-21',generated_at,
        total_items,sections_json,topic_groups_json,document_id,'SECRET' FROM daily_digests""")
        db.execute("""INSERT INTO digest_reviews SELECT '2026-10-21','private',fingerprint,
         reviewer_id,reviewed_at FROM digest_reviews""")
    assert api.get(root + "/latest").json()["digest_date"] == DAY
    assert api.get(root + "/history?limit=1").json() == [DAY]
    assert not reviewed(store, ReadScope(frozenset()), 1)
    with store.connection(write=True) as db:
        db.execute(
            "UPDATE daily_digests SET payload_json=payload_json||' ' WHERE digest_date=?", (DAY,)
        )
    assert api.get(root + "?date=" + DAY).status_code == 404
    with store.connection(write=True) as db:
        db.execute(
            "UPDATE daily_digests SET payload_json=? WHERE digest_date=?",
            (digest.model_dump_json(), DAY),
        )
        db.execute("UPDATE knowledge_objects SET deleted_at='now' WHERE id='ko-0'")
    assert api.get(root + "/latest").status_code == 404
