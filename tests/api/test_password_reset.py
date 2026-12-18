"""Recovery is independent from digest preferences and never grants a session."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from app.api.factory import create_app
from app.storage.knowledge.email_store import EmailStore
from tests.api.test_web_sessions import LOGIN, ORIGIN, TestClient, build, post, state

NEW = "another test phrase"
ADDRESS = {"email": LOGIN["email"]}


def runtime(tmp_path):
    base = build(tmp_path)
    sender = Mock()
    app = create_app(
        identity=base.state.identity, config=base.state.web_config, recovery_sender=sender
    )
    return app, sender, TestClient(app, base_url=ORIGIN)


def test_recovery_race(tmp_path, caplog):
    app, sender, api = runtime(tmp_path)
    assert post(api, "login", LOGIN).status_code == 200
    missing = post(api, "forgot-password", {"email": "nobody@example.org"})
    assert not sender.called
    ok = post(api, "forgot-password", ADDRESS)
    assert ok.status_code == missing.status_code == 202 and ok.json() == missing.json()
    token = sender.call_args.args[1]
    post(api, "forgot-password", ADDRESS)
    sender.assert_called_once()
    assert state(api)["viewer"] and not state(api)["registration_enabled"]
    assert (
        token not in caplog.text + ok.text
        and token.encode() not in app.state.identity.path.read_bytes()
    )
    assert api.get("/api/v1/auth/reset-password").status_code == 403
    payload = {"token": token, "new_password": NEW}

    def reset(_):
        return post(TestClient(app, base_url=ORIGIN), "reset-password", payload).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(reset, range(2))) == [204, 400]
    assert state(api)["viewer"] is None
    assert reset(0) == 400 and post(api, "login", LOGIN).status_code == 401
    assert post(api, "login", LOGIN | {"password": NEW}).status_code == 200
    with app.state.identity.connection() as db:
        assert (
            db.execute(
                "SELECT count(*) FROM security_events WHERE action='password_reset'"
            ).fetchone()[0]
            == 1
        )


@pytest.mark.parametrize("change", ["status='disabled'", "auth_version=auth_version+1", "expired"])
def test_invalidated(tmp_path, change):
    app, sender, api = runtime(tmp_path)
    post(api, "forgot-password", ADDRESS)
    token = sender.call_args.args[1]
    with app.state.identity.connection(write=True) as db:
        if change == "expired":
            db.execute("UPDATE account_challenges SET expires_at=unixepoch()")
        else:
            db.execute("UPDATE accounts SET " + change)
    assert post(api, "reset-password", {"token": token, "new_password": NEW}).status_code == 400


@pytest.mark.parametrize("reason", ["hard_bounce", "spam", "blocked", "unsubscribed"])
def test_suppression(tmp_path, reason):
    app, sender, api = runtime(tmp_path)
    store = EmailStore(app.state.identity.path)
    store.subscribe(LOGIN["email"])
    store.deactivate(LOGIN["email"], reason)
    assert post(api, "forgot-password", ADDRESS).status_code == 202
    assert sender.called == (reason == "unsubscribed")
    assert not store.active()
