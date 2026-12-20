import httpx
import pytest

from scripts.verify_deployment import body, get, login, main, public, runtime_image


@pytest.mark.parametrize("status", [200, 302, 401, 403, 429, 503])
def test_unexpected_response_never_passes(status):
    with pytest.raises(ValueError):
        body(httpx.Response(status, text="<html>login</html>"))


def test_bounded_get(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    calls = []

    def respond(req):
        calls.append(req)
        return httpx.Response(503)

    with httpx.Client(base_url="https://test", transport=httpx.MockTransport(respond)) as client:
        assert get(client, "/").status_code == 503 and len(calls) == 3


def test_wrong_digest():
    with pytest.raises(ValueError):
        runtime_image({"State": {"Running": True}, "Config": {"Image": "other"}}, "expected", "sha")


def test_login_expired_never_retries(monkeypatch, capsys):
    monkeypatch.setenv("RADAR_TEST_USER_PASSWORD", "private-marker")
    monkeypatch.setenv("RADAR_TEST_USER_EMAIL", "reader@example.org")
    calls = []

    def respond(req):
        calls.append(req.method)
        who = {"role": "user"} if req.method == "POST" else None
        return httpx.Response(
            200,
            json={"viewer": who, "csrf_token": "proof"},
            headers={"Set-Cookie": "__Host-ai_radar=test; Secure; Path=/"},
        )

    with httpx.Client(base_url="https://test", transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(ValueError):
            login(client, "user")
    assert calls == ["GET", "POST", "GET"] and "private-marker" not in str(capsys.readouterr())


@pytest.mark.parametrize(
    "args",
    [
        ["--base-url", "http://test"],
        ["--base-url", "https://test", "--synthetic"],
        ["--base-url", "https://test", "--chat"],
        ["--metrics"],
    ],
)
def test_parameters(monkeypatch, args):
    monkeypatch.setattr("sys.argv", ["verify", *args])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2


def test_wrong_host_not_accepted():
    def send(req):
        if req.url.path == "/":
            return httpx.Response(200, html='<script src="/assets/test.js"></script>')
        if req.url.path == "/assets/test.js":
            return httpx.Response(200, text="ok", headers={"Content-Type": "text/javascript"})
        if req.url.path == "/_internal/live":
            return httpx.Response(404)
        return httpx.Response(
            200, json={"status": "ready" if req.url.path.endswith("ready") else "ok"}
        )

    with httpx.Client(base_url="https://test", transport=httpx.MockTransport(send)) as c:
        with pytest.raises(ValueError, match="host"):
            public(c)


def test_no_session_when_staging_manifest_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RADAR_STAGING_ORIGIN", "https://test")
    monkeypatch.setattr(
        "sys.argv", ["verify", "--base-url", "https://test", "--compose", "--synthetic"]
    )
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
