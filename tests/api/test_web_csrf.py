from fastapi.testclient import TestClient

from tests.api.test_web_sessions import LOGIN, ORIGIN, ROOT, build, post, state


def test_csrf_origin_size_and_preflight(tmp_path):
    app = build(tmp_path)
    a, b = [TestClient(app, base_url=ORIGIN) for _ in range(2)]
    token = state(a)["csrf_token"]
    url = ROOT + "login"
    headers = {"origin": ORIGIN, "x-csrf-token": token}
    assert (
        a.options(
            url,
            headers={
                "origin": ORIGIN,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "x-csrf-token,content-type",
            },
        ).status_code
        == 200
    )
    for invalid in [
        {},
        {"origin": ORIGIN},
        {"x-csrf-token": token},
        headers | {"origin": "https://elsewhere.example"},
        headers | {"x-csrf-token": state(b)["csrf_token"]},
    ]:
        assert a.post(url, json=LOGIN, headers=invalid).status_code == 403
    assert a.post(url, headers=headers, content="bad").status_code == 415
    assert a.post(url, headers=headers, json={"x": "a" * 65536}).status_code == 413
    assert a.get(ROOT + "session?token=x").status_code == 403
    assert a.post(url, json=LOGIN, headers=headers).status_code == 200
    assert a.post(ROOT + "logout", json={}, headers=headers).status_code == 403
    assert state(a)["viewer"]
    assert (
        a.post(
            ROOT + "logout",
            json={"extra": 1},
            headers=headers | {"x-csrf-token": state(a)["csrf_token"]},
        ).status_code
        == 422
    )


def test_fail_closed_and_callback_boundaries(tmp_path):
    app = build(tmp_path)
    api = TestClient(app, base_url=ORIGIN)
    assert post(api, "login", LOGIN).status_code == 200
    for path, methods in app.openapi()["paths"].items():
        if path.startswith(ROOT):
            continue
        for method in methods:
            assert api.request(method, path).status_code == 403
    assert api.get("/api/v1/openapi.json").status_code == 403
    assert api.post("/api/webhook/zalo").status_code != 403
    assert api.post("/api/webhook/zalo/extra").status_code == 403
    assert api.get("/api/webhook/brevo").status_code == 403
    api.cookies.clear()
    api.cookies.set("__Host-ai_radar", "fake")
    assert state(api)["viewer"] is None
    with app.state.identity.connection(write=True) as db:
        db.execute("UPDATE accounts SET auth_version=3")
        db.execute("PRAGMA user_version=1")
    app.state.identity.path.rename(tmp_path / "detached")
    assert api.get(ROOT + "session").status_code == 503


def test_guest_expiry_and_untrusted_forwarded_scheme(tmp_path):
    app = build(tmp_path)
    sessions = app.state.accounts.sessions
    sessions.clock = lambda: 1000
    api = TestClient(app, base_url=ORIGIN)
    token = state(api)["csrf_token"]
    sessions.clock = lambda: 1600
    assert (
        api.post(
            ROOT + "login", json=LOGIN, headers={"origin": ORIGIN, "x-csrf-token": token}
        ).status_code
        == 403
    )
    http = TestClient(app, base_url="http://localhost")
    assert http.get(ROOT + "session", headers={"X-Forwarded-Proto": "https"}).status_code == 403
