import pytest
from fastapi.testclient import TestClient

from app.api.config import WebConfig
from app.api.factory import create_app
from app.services.identity.credentials import hash_password
from app.storage.knowledge.identity_store import IdentityStore

ORIGIN = "https://localhost"
ROOT = "/api/v1/auth/"
LOGIN = dict(email="reader@example.org", password="valid test password")


def build(tmp_path, **kw):
    db = IdentityStore(tmp_path / "accounts.db")
    db.bootstrap(LOGIN["email"], hash_password(LOGIN["password"]), 1)
    config = WebConfig(
        _env_file=None,
        auth_mode="accounts",
        public_origin=ORIGIN,
        origins=[ORIGIN],
        csrf_secret="k" * 32,
        **kw,
    )
    return create_app(config=config, identity=db)


def state(api):
    res = api.get(ROOT + "session")
    assert res.status_code == 200 and "no-store" in res.headers["cache-control"]
    return res.json()


def post(api, name, body=None):
    csrf = state(api)["csrf_token"]
    return api.post(ROOT + name, json=body or {}, headers={"origin": ORIGIN, "X-CSRF-Token": csrf})


def test_rotation_logout_and_devices(tmp_path):
    app = build(tmp_path)
    a, b = [TestClient(app, base_url=ORIGIN) for _ in range(2)]
    assert state(a)["viewer"] is None
    res = post(a, "login", LOGIN)
    assert res.status_code == 200
    assert set(res.json()["viewer"]) == {"id", "role", "display_name", "permissions"}
    name = "__Host-ai_radar"
    cookie = res.headers.get_list("set-cookie")[0]
    assert all(word in cookie for word in [name, "HttpOnly", "Secure", "SameSite=lax", "Path=/"])
    first = a.cookies[name]
    assert "domain=" not in cookie.lower() and first not in res.text
    assert post(a, "login", LOGIN).status_code == 200 and a.cookies[name] != first
    assert app.state.accounts.sessions.current(first) is None
    assert post(b, "login", LOGIN).status_code == 200
    assert post(a, "logout").status_code == 204 and name not in a.cookies
    assert post(a, "logout").status_code == 204
    assert state(b)["viewer"] and not state(a)["viewer"]
    assert post(a, "login", LOGIN).status_code == 200
    assert post(b, "logout-all").status_code == 204
    assert not state(a)["viewer"] and not state(b)["viewer"]
    assert post(a, "logout-all").status_code == 401
    assert first.encode() not in app.state.identity.path.read_bytes()


def test_failure_privacy_and_ip_limit(tmp_path):
    app = build(tmp_path)
    api = TestClient(app, base_url=ORIGIN)
    bad = LOGIN | dict(password="bad example credential")
    first = post(api, "login", bad)
    assert first.status_code == 401
    assert first.json() == post(api, "login", LOGIN | dict(email="none@example.org")).json()
    with app.state.identity.connection(write=True) as db:
        db.execute("UPDATE accounts SET status='disabled'")
    for i in range(4):
        api.headers["X-Forwarded-For"] = f"192.0.2.{i}"
        assert post(api, "login", LOGIN).json() == first.json()
    blocked = post(api, "login", LOGIN)
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0
    assert state(api)["viewer"] is None


def test_legacy_and_registration_off(tmp_path):
    api = TestClient(build(tmp_path), base_url=ORIGIN)
    assert post(api, "register", {"email": LOGIN["email"]}).status_code == 403
    assert (
        post(
            api, "verify-email", dict(token="bad", password=LOGIN["password"], display_name="K")
        ).status_code
        == 403
    )
    legacy = TestClient(create_app(config=WebConfig(_env_file=None)), base_url=ORIGIN)
    assert legacy.get(ROOT + "session").status_code == 204
    assert legacy.post(ROOT + "login", json=LOGIN).status_code == 403


def test_no_sender_in_live_preview(tmp_path):
    with pytest.raises(RuntimeError, match="test mailbox"):
        build(tmp_path, registration_enabled=True)
