"""A fresh SQLite file, real HTTP middleware and a private in-memory mailbox."""

from fastapi.testclient import TestClient

from app.api.config import WebConfig
from app.api.factory import create_app
from app.services.identity.credentials import hash_password
from app.storage.knowledge.identity_store import IdentityStore


def test_signup_sign_in_and_revoke(tmp_path, caplog):
    store = IdentityStore(tmp_path / "accounts.db")
    store.bootstrap("owner@example.org", hash_password("owner test credential"), 1)
    origin = "https://localhost"
    config = WebConfig(
        _env_file=None,
        auth_mode="accounts",
        public_origin=origin,
        origins=[origin],
        registration_enabled=True,
        csrf_secret="e" * 40,
    )
    mail = {}
    app = create_app(identity=store, config=config, registration_sender=mail.__setitem__)
    a, b = [TestClient(app, base_url=origin) for _ in range(2)]
    root = "/api/v1/auth/"

    def session(api):
        return api.get(root + "session").json()

    def submit(api, route, **body):
        token = session(api)["csrf_token"]
        return api.post(root + route, json=body, headers={"origin": origin, "X-CSRF-Token": token})

    email = "new-account@example.org"
    password = "correct private test input"
    assert submit(a, "register", email=email).status_code == 202
    assert (
        submit(
            a, "verify-email", token=mail[email], display_name="June", password=password
        ).status_code
        == 201
    )
    assert session(a)["viewer"] is None
    assert (
        submit(
            a, "verify-email", token=mail[email], display_name="June", password=password
        ).status_code
        == 400
    )
    for api in (a, b):
        res = submit(api, "login", email=email, password=password)
        assert res.status_code == 200
        viewer = res.json()["viewer"]
        assert (
            viewer["role"] == "user"
            and "health.read" in viewer["permissions"]
            and "monitoring.read" not in viewer["permissions"]
        )
        assert api.get("/api/v1/admin/activity").status_code == 403
    assert submit(a, "logout").status_code == 204
    assert not session(a)["viewer"] and session(b)["viewer"]
    assert submit(a, "login", email=email, password=password).status_code == 200
    assert submit(b, "logout-all").status_code == 204
    assert not session(a)["viewer"] and not session(b)["viewer"]
    assert all(value not in caplog.text for value in (mail[email], email, password))
