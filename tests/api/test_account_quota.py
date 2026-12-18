"""Exercise real web sessions, SQLite admission, provider prompts and delivery."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.config.qa import QAConfig
from app.services.qa import AnswerDraft, QAUnavailableError
from app.services.repository.bootstrap import create_chat_service, create_qa_service
from app.services.retrieval.retrieval_models import RetrievalResponse, RetrievalResult
from tests.api.test_chat import BODY, PATH, STREAM, frames
from tests.api.test_public_content import PUBLIC
from tests.api.test_route_permissions import account_app, browser
from tests.api.test_routes import bound as bound
from tests.fakes.llm import make_qa_provider

QUOTA = "/api/v1/me/quota"


def setup(bound, tmp_path, limit=1, outcome=None):
    path = tmp_path / "private.db"
    init = SimpleNamespace(
        config=SimpleNamespace(sqlite_path=path), sqlite_store=bound.browse.access._store
    )
    settings = SimpleNamespace(qa=QAConfig())
    provider = make_qa_provider(
        "question",
        outcome
        or AnswerDraft(
            answer="Visible information from the selected article [K1].",
            confidence=0.9,
            citation_ids=["K1"],
        ),
    )
    qa = create_qa_service(init, bound.retrieval, provider, settings)
    chat = create_chat_service(init, qa, settings)
    bad = RetrievalResult(knowledge_id="3", title="SECRET", source_url="https://example.org/SECRET")
    hits = RetrievalResponse(query="question", results=[bad])
    bound.retrieval.get_related_items.return_value = hits
    bound.retrieval.search.return_value = hits
    app = account_app(
        replace(bound, qa=qa, chat=chat), path, public_sources=PUBLIC, chat_daily_limit=limit
    )
    with app.state.identity.connection(write=True) as db:
        db.execute("UPDATE knowledge_objects SET content_text='SECRET',title='SECRET' WHERE id='3'")
        db.execute(
            "UPDATE knowledge_objects SET source_url='https://example.org/?SECRET' WHERE id='0'"
        )
    return app, provider


def test_one_remaining(bound, tmp_path):
    app, provider = setup(bound, tmp_path)
    now = [86400 * 20000 - 1]
    app.state.accounts.sessions.clock = lambda: now[0]
    one, two = [browser(app, "alice") for _ in range(2)]
    assert browser(app).get(QUOTA).status_code == 401
    assert one.get(QUOTA).json()["used"] == 0
    assert (
        one.post(PATH, json=dict(BODY, context_knowledge_id="3"), headers=STREAM).status_code == 404
    )
    assert one.post(PATH, json=dict(BODY, query="")).status_code == 422
    assert not provider.calls
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(
                lambda api, headers: api.post(PATH, json=BODY, headers=headers),
                [one, two],
                [{}, STREAM],
            )
        )
    ok, limited = sorted(results, key=lambda r: r.status_code)
    assert (ok.status_code, limited.status_code) == (200, 429)
    assert limited.headers["retry-after"] == "1"
    assert limited.headers["content-type"] == "application/json"
    assert "Visible" in ok.text and "SECRET" not in ok.text
    assert len(provider.calls) == 2 and "SECRET" not in str(provider.calls)
    assert one.get(QUOTA).json()["used"] == 1
    assert browser(app, "bob").get(QUOTA).json()["used"] == 0
    assert set(one.get(QUOTA).json()) == {"used", "limit", "reset_at"}
    now[0] += 1
    assert two.get(QUOTA).json()["used"] == 0


def test_revoke_during_stream(bound, tmp_path):
    app, provider = setup(bound, tmp_path)
    api = browser(app, "alice")

    def revoke():
        with app.state.identity.connection(write=True) as db:
            db.execute("UPDATE accounts SET status='disabled' WHERE display_name='alice'")

    provider._call_hook = revoke
    result = list(frames(api.post(PATH, json=BODY, headers=STREAM)))
    assert [kind for kind, _ in result] == ["meta", "error"]
    assert result[-1][1]["code"] == "access_revoked"
    assert "Visible" not in str(result)
    assert api.get(QUOTA).status_code == 401


@pytest.mark.parametrize("name", ["alice", "admin"])
def test_disabled_and_busy(bound, tmp_path, name):
    app, provider = setup(bound, tmp_path, 0)
    api = browser(app, name)
    assert api.post(PATH, json=BODY, headers=STREAM).status_code == 429
    with app.state.identity.connection(write=True):
        assert api.post(PATH, json=BODY).status_code == 503
    assert not provider.calls
    assert api.get(QUOTA).json()["used"] == 0


def test_accepted_failure_consumes_once(bound, tmp_path):
    app, _ = setup(bound, tmp_path, outcome=QAUnavailableError("budget"))
    api = browser(app, "alice")
    assert list(frames(api.post(PATH, json=BODY, headers=STREAM)))[-1][0] == "error"
    assert api.post(PATH, json=BODY).status_code == 429
    assert api.get(QUOTA).json()["used"] == 1


def test_stale_tab(bound, tmp_path):
    app, _ = setup(bound, tmp_path)
    a = browser(app, "alice")
    b = browser(app, "bob")
    assert b.get(QUOTA, headers={"X-CSRF-Token": a.headers["X-CSRF-Token"]}).status_code == 401
