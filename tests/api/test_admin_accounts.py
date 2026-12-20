import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from tests.api.test_route_permissions import account_app, browser
from tests.api.test_web_sessions import LOGIN, ROOT, state

PEOPLE = "/api/v1/admin/accounts"
EVENTS = "/api/v1/admin/security-events"


@pytest.fixture
def team(tmp_path):
    app = account_app(None, tmp_path / "db")
    admin = browser(app, "admin")
    rows = admin.get(PEOPLE).json()["items"]
    return app, admin, next(r["id"] for r in rows if r["display_name"] == "alice")


def test_directory_and_audit(team, caplog):
    app, admin, uid = team
    guest, user = browser(app), browser(app, "alice")
    for path in (PEOPLE, EVENTS):
        assert guest.get(path).status_code == 401
        assert user.get(path).status_code == 403
        assert admin.get(path + "?cursor=oops").status_code == 400
    assert user.get(PEOPLE + "/" + uid).status_code == 403
    assert user.put(PEOPLE + "/" + uid + "/role", json={"role": "admin"}).status_code == 403
    assert admin.put(PEOPLE + "/missing/status", json={"status": "active"}).status_code == 404
    row = admin.get(PEOPLE + "?role=user&limit=1").json()
    assert row["next_cursor"] and len(row["items"]) == 1
    assert (
        admin.get(PEOPLE, params=dict(role="user", cursor=row["next_cursor"])).json()["items"][0][
            "id"
        ]
        != row["items"][0]["id"]
    )
    first = admin.get(EVENTS + "?limit=1").json()
    with app.state.identity.connection(write=True) as db:
        db.execute(
            "INSERT INTO account_challenges(token_hash,purpose,account_id,auth_version,expires_at) "
            "VALUES(?, 'reset',?,1,?)",
            (b"sentinel-token", uid, 2**32),
        )
    assert admin.put(PEOPLE + "/" + uid + "/status", json={"status": "disabled"}).status_code == 200
    assert state(user)["viewer"] is None
    second = admin.get(EVENTS, params=dict(cursor=first["next_cursor"])).json()["items"]
    assert second and first["items"][0] not in second
    change = admin.get(EVENTS + "?action=account_status").json()["items"][0]
    assert (change["old_value"], change["new_value"], change["target_id"]) == (
        "active",
        "disabled",
        uid,
    )
    store = app.state.identity
    with store.connection(write=True) as db:
        assert not db.execute("SELECT 1 FROM account_challenges").fetchone()
        store.audit(db, 1, "expired", None)
        store.audit(db, int(time.time()), "current", None)
        assert not db.execute("SELECT 1 FROM security_events WHERE action='expired'").fetchone()
        data = str([tuple(r) for r in db.execute("SELECT * FROM security_events")])
    data += caplog.text + admin.get(EVENTS).text + admin.get(PEOPLE).text
    for marker in (
        "alice@example.org",
        LOGIN["email"],
        LOGIN["password"],
        "sentinel-token",
        "$argon2",
        state(admin)["csrf_token"],
    ):
        assert marker not in data


@pytest.mark.parametrize(("field", "value"), [("role", "user"), ("status", "disabled")])
def test_concurrent_admin_changes(team, field, value):
    app, a, uid = team
    owner = state(a)["viewer"]["id"]
    assert a.put(f"{PEOPLE}/{uid}/role", json={"role": "admin"}).status_code == 200
    b = browser(app, "alice")
    gate = Barrier(2)

    def change(client, target):
        gate.wait(timeout=5)
        return client.put(f"{PEOPLE}/{target}/{field}", json={field: value}).status_code

    with ThreadPoolExecutor(2) as pool:
        results = sorted(pool.map(change, [a, b], [uid, owner]))
    assert results == [200, 401] or results == [200, 403]
    with app.state.identity.connection() as db:
        assert (
            db.execute(
                "SELECT COUNT(*) FROM accounts WHERE role='admin' AND status='active'"
            ).fetchone()[0]
            == 1
        )


def test_atomic_failure(team):
    app, admin, uid = team
    with app.state.identity.connection(write=True) as db:
        db.execute("""CREATE TRIGGER reject BEFORE INSERT ON security_events
        WHEN NEW.action='account_role' BEGIN SELECT RAISE(ABORT,'audit unavailable'); END""")
    admin._transport.raise_server_exceptions = False
    assert admin.put(f"{PEOPLE}/{uid}/role", json={"role": "admin"}).status_code >= 500
    with app.state.identity.connection() as db:
        assert tuple(
            db.execute("SELECT role,auth_version FROM accounts WHERE id=?", (uid,)).fetchone()
        ) == ("user", 1)


def test_recent_auth(team):
    app, admin, uid = team
    owner = state(admin)["viewer"]["id"]
    assert admin.put(f"{PEOPLE}/{owner}/status", json={"status": "disabled"}).status_code == 409
    assert admin.put(f"{PEOPLE}/{owner}/role", json={"role": "user"}).status_code == 409
    now = time.time()
    app.state.accounts.sessions.clock = lambda: now + 301
    path = f"{PEOPLE}/{uid}/revoke-sessions"
    assert admin.post(path, json={}).status_code == 403
    assert (
        admin.post(
            ROOT + "reauthenticate", json={"current_password": "incorrect password"}
        ).status_code
        == 400
    )
    fresh = admin.post(ROOT + "reauthenticate", json={"current_password": LOGIN["password"]})
    assert fresh.status_code == 200
    assert admin.post(path, json={}).status_code == 403
    admin.headers["X-CSRF-Token"] = fresh.json()["csrf_token"]
    assert admin.post(path, json={}).status_code == 200
