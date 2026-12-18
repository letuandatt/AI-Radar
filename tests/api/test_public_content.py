"""Account API over a mixed repository, including search providers that over-return."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError

from app.api.config import PublicSource
from app.services.retrieval.retrieval_models import RetrievalResponse, RetrievalResult
from tests.api.test_route_permissions import account_app, browser
from tests.api.test_routes import bound as bound

PUBLIC = [{"source_type": "rss", "source_name": "source"}]
ROOT = "/api/v1/knowledge"
SEARCH = "/api/v1/retrieval/search"


@pytest.mark.parametrize(
    "kind,name", [("rss", "*"), ("rss", ""), ("manual", "source"), ("rss", " source")]
)
def test_exact(kind, name):
    with pytest.raises(ValidationError):
        PublicSource(source_type=kind, source_name=name)


def test_no_sources(bound, tmp_path):
    app = account_app(bound, tmp_path / "private.db")
    guest = browser(app)
    assert guest.get(ROOT).json()["total"] == 0
    assert guest.get(ROOT + "/facets").json() == []
    assert guest.get(ROOT + "/0").status_code == 404
    assert guest.get("/api/v1/digest/latest").status_code == 404
    assert guest.get("/api/v1/digest/history").json() == []


def test_mixed(bound, tmp_path):
    app = account_app(bound, tmp_path / "private.db", public_sources=PUBLIC)
    with app.state.identity.connection(write=True) as db:
        db.execute("UPDATE knowledge_objects SET deleted_at='2026-01-01' WHERE id='2'")
        db.execute(
            "UPDATE knowledge_objects SET source_url='https://site.org/a?SECRET' WHERE id='0'"
        )
        db.execute("UPDATE knowledge_objects SET content_text='SECRET',title='SECRET' WHERE id='3'")
    admin = browser(app, "admin")
    alice = browser(app, "alice")
    guest = browser(app)
    for api in [guest, alice]:
        assert api.get(ROOT + "/facets").json() == PUBLIC
        last = api.get(ROOT + "?limit=1&offset=1").json()
        assert last["total"] == 2 and last["items"][0]["id"] == "1"
        assert api.post(ROOT + "/search", json={"source_types": ["github"]}).json()["total"] == 0
        assert "SECRET" not in api.get(ROOT + "/0").text
        for suffix in ("/2", "/3", "/3/related", "/missing"):
            assert api.get(ROOT + suffix).status_code == 404
    assert "SECRET" in admin.get(ROOT + "/3").text
    for method in ("vector", "hybrid"):
        assert guest.post(SEARCH, json={"query": "x", "method": method}).status_code == 403
    bound.retrieval.search.assert_not_called()
    rows = [
        RetrievalResult(
            knowledge_id=i,
            title=title,
            source_name="source",
            source_type=kind,
            source_url="https://user:SECRET@example.org",
        )
        for i, title, kind in [("3", "SECRET", "github"), ("1", "OK", "rss")]
    ]
    bound.retrieval.search.return_value = RetrievalResponse(query="x", results=rows)
    bound.retrieval.get_related_items.return_value = bound.retrieval.search.return_value
    assert "SECRET" not in guest.get(ROOT + "/0/related").text
    assert bound.retrieval.search.call_args.kwargs == dict(
        method="keyword", candidate_ids={"1"}, top_k=3
    )
    assert alice.get(ROOT + "/0/related").json()["total_matches"] == 1
    assert bound.retrieval.get_related_items.call_args.kwargs["candidate_ids"] == {"1"}
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(lambda api: api.post(SEARCH, json={"query": "x"}).text, [alice, admin])
        )
    assert "SECRET" not in results[0] and "SECRET" in results[1]
    assert {c.kwargs["candidate_ids"] for c in bound.retrieval.search.call_args_list[-2:]} == {
        frozenset("01"),
        frozenset("013"),
    }
    bound.retrieval.keyword_ready = False
    assert guest.post(SEARCH, json={"query": "x", "method": "keyword"}).status_code == 503


def test_search_throttle(bound, tmp_path):
    app = account_app(bound, tmp_path / "private.db", public_sources=PUBLIC)
    api = browser(app)
    for _ in range(30):
        assert api.post(SEARCH, json={"query": "x", "method": "keyword"}).status_code == 200
    assert api.post(SEARCH, json={"query": "x", "method": "keyword"}).status_code == 429
    assert browser(app, "bob").post(SEARCH, json={"query": "x"}).status_code == 200
