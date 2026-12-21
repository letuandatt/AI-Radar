"""Disposable Compose project. Never reads operator env, published ports or volumes."""

import json
import os
import secrets
import socket
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import yaml

from tests.deployment.test_image_metadata import docker

ROOT = Path(__file__).resolve().parents[2]


def check_browser(origin, password):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        page = browser.new_page()
        calls = []
        page.on("request", lambda req: calls.append((req.method, req.url)))
        page.goto(origin)
        page.get_by_text("Public container story", exact=True).first.wait_for()
        assert "Internal container story" not in page.locator("body").inner_text()
        for path in (
            "/knowledge/Public",
            "/digest",
            "/settings",
            "/register",
            "/forgot-password",
            "/verify-email#token=probe-value",
            "/reset-password#token=probe-value",
        ):
            assert page.goto(origin + path).ok
            page.wait_for_load_state("networkidle")
            assert page.reload().ok
            page.wait_for_load_state("networkidle")
            assert "couldn’t check" not in page.locator("body").inner_text().lower()
        assert not any(method == "POST" and "/auth/" in url for method, url in calls)
        page.goto(origin + "/login")
        page.locator("input[name=email]").fill("owner@example.org")
        page.locator("input[name=password]").fill(password)
        page.locator("form").get_by_role("button", name="Sign in", exact=True).click()
        page.get_by_role("paragraph").filter(has_text="Administrator").wait_for()
        with page.expect_response(lambda r: "/api/v1/admin/accounts" in r.url) as received:
            page.goto(origin + "/admin/accounts")
        assert received.value.ok
        assert page.reload().ok
        browser.close()


def wait_public(client):
    for _ in range(60):
        try:
            res = client.get("/api/v1/health")
            if res.status_code == 200 and res.json() == {"status": "ok"}:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    pytest.fail("No healthy same-origin API")


def check_boundaries(c):
    assert c.get("/api/v1/ready").json()["status"] == "ready"
    assert c.get("/api/v1/knowledge/Public").status_code == 200
    assert c.get("/api/v1/knowledge/Internal").status_code == 404
    assert c.get("/api/v1/admin/accounts").status_code == 401
    for path in (
        "/_internal/live",
        "/%5Finternal/live",
        "/assets/missing.js",
        "/api/v1/missing",
        "/assets/%2e%2e/index.html",
        "/.env",
        "/api/v1/docs",
    ):
        assert c.get(path).status_code >= 400
    for path in ("/api/webhook/brevo", "/api/webhook/zalo", "/api/email/unsubscribe"):
        assert c.post(path, json={}).status_code >= 400
    assert c.head("/settings").headers["cache-control"] == "no-store"
    assert "javascript" in c.get("/theme-init.js").headers["content-type"]
    assert c.post("/login").status_code >= 400
    assert c.get("/", headers={"Host": "example.org"}).status_code == 403


@pytest.mark.integration
@pytest.mark.skipif(not os.getenv("RADAR_TEST_IMAGE"), reason="Requires test app and proxy images")
def test_container_stack(tmp_path):
    password = secrets.token_urlsafe(24)
    config = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    services = config["services"]
    for service in ("app", "proxy"):
        services[service].pop("build")
    # Rehearse the native bind-mount transition entirely under this temp project.
    services["source"] = {
        "image": services["qdrant"]["image"],
        "networks": ["storage"],
        "volumes": ["./qdrant_storage:/qdrant/storage"],
    }
    app = services["app"]
    app.pop("env_file")
    app["environment"].update(
        WEB_CSRF_SECRET=secrets.token_urlsafe(36),
        COHERE_API_KEY="",
        ACQUISITION_SCHEDULE_ENABLED="false",
        WEB_PUBLIC_SOURCES=json.dumps([{"source_type": "rss", "source_name": "Public"}]),
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    file = tmp_path / "compose.yaml"
    file.write_text(yaml.safe_dump(config))
    env = {
        **os.environ,
        "RADAR_PORT": str(port),
        "RADAR_IMAGE": os.environ["RADAR_TEST_IMAGE"],
        "RADAR_PROXY_IMAGE": os.environ["RADAR_TEST_PROXY"],
        "SMOKE_PASSWORD": password,
    }
    project = "radar" + uuid4().hex

    def compose(*args, data=None, check=True):
        return subprocess.run(
            ["docker", "compose", "-p", project, "-f", str(file), *args],
            env=env,
            cwd=tmp_path,
            text=True,
            input=data,
            timeout=240,
            capture_output=True,
            check=check,
        )

    try:
        compose("up", "-d", "source", "qdrant")
        compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "--entrypoint",
            "python",
            "app",
            "-",
            data=(ROOT / "tests/deployment/transfer_vectors.py").read_text(),
        )
        compose("stop", "source")
        compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "--entrypoint",
            "python",
            "-e",
            "SMOKE_PASSWORD",
            "app",
            "-",
            data=(ROOT / "tests/deployment/seed.py").read_text(),
        )
        for mode in ("update", "digest"):
            result = compose("run", "--rm", "--no-deps", "-T", "app", mode, "--dry-run")
            assert "DRY RUN" in result.stdout
        started = time.monotonic()
        compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "120", "proxy")
        with httpx.Client(base_url=origin, timeout=5, trust_env=False) as client:
            wait_public(client)
            check_boundaries(client)
            elapsed = time.monotonic() - started
            container_ids = compose("ps", "-q", "app", "proxy", "qdrant").stdout.split()
            assert len(container_ids) == 3
            samples = docker(
                "stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}}", *container_ids
            ).stdout.splitlines()
            print(
                "RADAR_SAMPLE "
                + json.dumps({"startup_seconds": round(elapsed, 2), "idle_memory": samples})
            )
            check_browser(origin, password)
            cid = compose("ps", "-q", "app").stdout.strip()
            compose("stop", "app")
            assert docker("inspect", "--format", "{{.State.ExitCode}}", cid).stdout.strip() == "0"
            compose(
                "up",
                "-d",
                "--no-build",
                "--wait",
                "--wait-timeout",
                "120",
                "--force-recreate",
                "qdrant",
                "app",
                "proxy",
            )
            wait_public(client)
            check_boundaries(client)
            assert "probe-value" not in compose("logs").stdout
    except Exception as exc:
        if isinstance(exc, subprocess.CalledProcessError):
            print(
                exc.stderr[-2000:]
                .replace(password, "***")
                .replace(app["environment"]["WEB_CSRF_SECRET"], "***")
            )
        # The fixture contains only generated test data. Never echo cookies or environment.
        print(compose("ps", "-a", check=False).stdout)
        logs = compose("logs", "--tail", "40", check=False).stdout
        print(logs.replace(password, "***").replace(app["environment"]["WEB_CSRF_SECRET"], "***"))
        raise
    finally:
        compose("down", "-v", "--remove-orphans", check=False)
