"""Independent expectations for the account-mode HTTP surface."""

from fastapi.testclient import TestClient

from app.api.config import WebConfig
from app.api.dependencies import AUTH, CALLBACKS
from app.api.factory import create_app
from app.services.identity.credentials import hash_password
from app.services.identity.policy import POLICY
from app.storage.knowledge.identity_store import IdentityStore
from tests.api.test_admin import bound as bound  # noqa: F401
from tests.api.test_web_sessions import LOGIN, ORIGIN, post, state


def account_app(services, path, **options):
    store = IdentityStore(path)
    password = hash_password(LOGIN["password"])
    store.bootstrap(LOGIN["email"], password, 1)
    with store.connection(write=True) as db:
        for name in ("alice", "bob"):
            store.insert_account(db, name + "@example.org", name, password, 1)
    cfg = WebConfig(
        _env_file=None,
        auth_mode="accounts",
        csrf_secret="s" * 32,
        public_origin=ORIGIN,
        origins=[ORIGIN],
        **options,
    )
    return create_app(services, config=cfg, identity=store)


def browser(app, name=""):
    client = TestClient(app, base_url=ORIGIN)
    if name:
        data = (
            LOGIN
            if name == "admin"
            else dict(email=name + "@example.org", password=LOGIN["password"])
        )
        assert post(client, "login", data).status_code == 200
    client.headers.update({"origin": ORIGIN, "X-CSRF-Token": state(client)["csrf_token"]})
    return client


def test_classify_all_routes(bound):
    _, cfg, _, services = bound
    app = account_app(services, cfg.sqlite_path)
    operations = {
        (method.upper(), path) for path, ops in app.openapi()["paths"].items() for method in ops
    }
    assert operations == AUTH | {(method, "/api/v1" + path) for method, path in POLICY}
    assert len(CALLBACKS) == 4

    @app.get("/api/v1/unassigned", include_in_schema=False)
    def private():
        raise AssertionError

    client = browser(app, "admin")
    for path in [
        "/api/v1/unassigned",
        "/api/v1/openapi.json",
        "/api/v1/docs",
        "/api/webhook/zalo/nested",
        "/api/v1/admin/activity/",
    ]:
        assert client.get(path).status_code == 403
    assert client.head("/api/v1/health").status_code == 403
    assert client.get("/api/v1/health").json() == {"status": "ok"}


def test_direct_access_and_demotion(bound):
    _, cfg, _, services = bound
    app = account_app(services, cfg.sqlite_path)
    for name in ["", "alice", "bob"]:
        api = browser(app, name)
        denied = 403 if name else 401
        for path in [
            "statistics",
            "source-health",
            "notifications",
            "notifications/fake",
            "llm/usage",
            "llm/status",
            "admin/activity",
            "admin/integrations",
        ]:
            assert api.get("/api/v1/" + path, headers={"X-Role": "admin"}).status_code == denied
        assert (
            api.post("/api/v1/knowledge", json={"url": "https://example.org"}).status_code == denied
        )
        assert (
            api.put("/api/v1/admin/integrations/log", json={"paused": True}).status_code == denied
        )
    assert not services.notifications.paused_channels()
    admin = browser(app, "admin")
    url = "/api/v1/admin/integrations"
    assert admin.get(url).json()["can_edit"]
    assert admin.put(url + "/log", json={"paused": True}).status_code == 200
    assert admin.put(url + "/email", json={"paused": True}).status_code == 409
    with app.state.identity.connection(write=True) as db:
        db.execute("UPDATE accounts SET role='user' WHERE role='admin'")
    assert admin.put(url + "/log", json={"paused": False}).status_code == 403
    assert services.notifications.paused_channels() == {"log"}
    with app.state.identity.connection(write=True) as db:
        db.execute("UPDATE accounts SET status='disabled'")
    assert admin.get(url).status_code == 401


def test_recheck_inside_write_transaction(bound, monkeypatch):
    _, cfg, _, services = bound
    app = account_app(services, cfg.sqlite_path)
    api = browser(app, "admin")
    store = services.notifications
    original = store.set_paused

    def race(*args, **kwargs):
        with app.state.identity.connection(write=True) as db:
            db.execute("UPDATE accounts SET role='user'")
        return original(*args, **kwargs)

    monkeypatch.setattr(store, "set_paused", race)
    res = api.put("/api/v1/admin/integrations/log", json={"paused": True})
    assert res.status_code == 403 and not store.paused_channels()
