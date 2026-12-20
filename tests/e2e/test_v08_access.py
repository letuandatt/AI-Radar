"""Release rehearsal with disposable databases and isolated mail and inference."""

import sys
from dataclasses import replace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.api.config import WebConfig
from app.api.factory import create_app
from app.services.feedback.migration import migrate
from app.services.feedback.service import FeedbackService
from app.storage.knowledge.identity_store import IdentityStore
from scripts import manage_accounts
from tests.api.test_account_quota import setup
from tests.api.test_chat import BODY, PATH, STREAM
from tests.api.test_route_permissions import browser
from tests.api.test_routes import bound as bound
from tests.api.test_web_sessions import LOGIN, ORIGIN, post, state

NEW = "another test password"


def test_reader_lifecycle(bound, tmp_path):
    base, _ = setup(bound, tmp_path, limit=2)
    store = base.state.identity
    with store.connection() as db:
        owner = db.execute("SELECT owner_id FROM identity_state").fetchone()[0]
    assert migrate(store, owner, backup=tmp_path / "old.db").activated
    mail = Mock()
    app = create_app(
        replace(base.state.services, feedback=FeedbackService(bound.browse.access)),
        config=base.state.web_config.model_copy(update={"registration_enabled": True}),
        registration_sender=mail,
        identity=store,
    )
    guest = browser(app)
    data = dict(email="visitor@example.org")
    assert post(guest, "register", data).status_code == 202
    payload = dict(display_name="Visitor", token=mail.call_args.args[1], password=NEW)
    assert post(guest, "verify-email", payload).status_code == 201
    assert post(guest, "verify-email", payload).status_code == 400
    assert not state(guest)["viewer"]
    credentials = dict(**data, password=NEW)
    assert post(guest, "login", credentials).status_code == 200
    session = state(guest)
    guest.headers["X-CSRF-Token"] = session["csrf_token"]
    for headers in ({}, STREAM):
        answer = guest.post(PATH, json=BODY, headers=headers)
        assert answer.status_code == 200 and "SECRET" not in answer.text
    assert guest.post(PATH, json=BODY).status_code == 429
    feedback = "/api/v1/knowledge/0/feedback"
    assert guest.put(feedback, json=dict(rating="useful")).status_code == 200
    assert browser(app, "bob").get(feedback).json()["rating"] is None
    member = "/api/v1/admin/accounts/" + session["viewer"]["id"]
    admin = browser(app, "admin")
    assert admin.put(member + "/role", json=dict(role="admin")).status_code == 200
    assert not state(guest)["viewer"]
    assert post(guest, "login", credentials).json()["viewer"]["role"] == "admin"
    assert admin.put(member + "/status", json=dict(status="disabled")).status_code == 200
    assert not state(guest)["viewer"]
    assert post(guest, "login", credentials).status_code == 401


def test_offline_restore_and_recovery(tmp_path, monkeypatch, capsys):
    path = tmp_path / "fresh.db"
    monkeypatch.setenv("SQLITE_PATH", str(path))
    monkeypatch.setattr(sys, "stdin", Mock(isatty=lambda: True))

    def cli(*args, inputs=()):
        monkeypatch.setattr(sys, "argv", ["manage", *map(str, args)])
        monkeypatch.setattr(manage_accounts, "getpass", Mock(side_effect=inputs))
        return manage_accounts.main()

    assert cli("init-repository") == 0
    assert cli("init-repository") == 1
    original = tmp_path / "legacy.db"
    assert cli("backup", "--output", original) == 0
    assert cli("backup", "--output", original) == 1
    assert (
        cli("bootstrap-admin", inputs=[LOGIN["email"], LOGIN["password"], LOGIN["password"]]) == 0
    )
    store = IdentityStore(path)
    with store.connection() as db:
        owner = db.execute("SELECT owner_id FROM identity_state").fetchone()[0]
    command = ("migrate-feedback", "--owner-id", owner)
    assert cli(*command, "--dry-run") == 0
    assert cli(*command, "--backup", tmp_path / "before.db") == 0
    config = WebConfig(
        _env_file=None,
        auth_mode="accounts",
        public_origin=ORIGIN,
        origins=[ORIGIN],
        csrf_secret="k" * 32,
    )
    mail = Mock()
    app = create_app(config=config, identity=store, recovery_sender=mail)
    admin = browser(app, "admin")
    assert post(admin, "forgot-password", dict(email=LOGIN["email"])).status_code == 202
    code = mail.call_args.args[1]
    restored = tmp_path / "restored.db"
    assert cli("backup", "--output", restored) == 0
    monkeypatch.setenv("SQLITE_PATH", str(restored))
    assert cli("invalidate-restored") == 0
    copy = IdentityStore(restored)
    restart = create_app(config=config, identity=copy, recovery_sender=mail)
    stale = TestClient(restart, base_url=ORIGIN, cookies=admin.cookies)
    assert state(stale)["viewer"] is None
    assert post(stale, "reset-password", dict(token=code, new_password=NEW)).status_code == 400
    before = browser(restart, "admin")
    with copy.connection(write=True) as db:
        db.execute("UPDATE accounts SET status='disabled'")
        reader = copy.insert_account(db, "test@example.org", "User", "test", 1)
    with pytest.raises(RuntimeError):
        copy.check_mode(True)
    assert cli("recover-admin", "--admin-id", reader, inputs=[NEW, NEW]) == 1
    assert cli("recover-admin", "--admin-id", owner, inputs=[NEW, NEW]) == 0
    copy.check_mode(True)
    assert state(before)["viewer"] is None
    assert post(stale, "login", LOGIN).status_code == 401
    assert post(stale, "login", LOGIN | dict(password=NEW)).status_code == 200
    with copy.connection() as db:
        assert (
            db.execute(
                "SELECT COUNT(*) FROM security_events WHERE action IN "
                "('admin_recovery','restore_invalidated')"
            ).fetchone()[0]
            == 2
        )
    assert NEW not in str(capsys.readouterr())
    IdentityStore(original).check_mode(False)


@pytest.mark.parametrize(
    "host", ["127.0.0.2", "10.1.2.3", "intranet", "dev.local", "app.localhost"]
)
def test_mail_cannot_publish_local_links(host):
    origin = "https://" + host
    with pytest.raises(ValueError):
        WebConfig(
            _env_file=None,
            auth_mode="accounts",
            public_origin=origin,
            origins=[origin],
            csrf_secret="k" * 32,
            account_mail_enabled=True,
            mail_tracking_disabled=True,
            trusted_proxy=True,
            allowed_hosts=[host],
        )
