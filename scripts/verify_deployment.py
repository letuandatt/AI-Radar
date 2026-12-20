"""Verify HTTPS, installed artifacts and optional disposable staging sessions."""

import argparse
import json
import os
import re
import ssl
import time

import httpx

from scripts.validate_deployment import (
    COMPOSE,
    PRIVATE,
    compose_env,
    database,
    output,
    private_env,
    release_images,
    require,
)

API = "/api/v1"


def get(client, path):
    for attempt in range(3):
        try:
            response = client.get(path)
            if response.status_code not in (502, 503, 504) or attempt == 2:
                return response
        except httpx.TransportError:
            if attempt == 2:
                raise
        time.sleep(2)


def body(response):
    require(
        response.status_code == 200
        and response.headers.get("content-type", "").split(";")[0] == "application/json",
        "JSON",
    )
    data = response.json()
    require(isinstance(data, dict), "object")
    return data


def public(client):
    home = get(client, "/")
    require(home.status_code == 200 and "text/html" in home.headers.get("content-type", ""), "home")
    asset = re.search(r'src="(/assets/[\w.-]+\.js)"', home.text)
    require(asset, "bundle")
    js = get(client, asset[1])
    require(
        js.status_code == 200
        and "javascript" in js.headers.get("content-type", "")
        and js.content
        and not js.content.lstrip().startswith(b"<"),
        "script",
    )
    require(
        body(get(client, API + "/health")) == {"status": "ok"}
        and body(get(client, API + "/ready"))["status"] == "ready",
        "health",
    )
    require(get(client, "/_internal/live").status_code == 404, "internal route")
    require(
        client.get("/", headers={"Host": "wrong.invalid"}).status_code in (400, 403, 421), "host"
    )


def login(c, role, *, account=None):
    session = body(get(c, API + "/auth/session"))
    require(session["viewer"] is None and any(k.secure for k in c.cookies.jar), "guest cookie")
    c.headers["X-CSRF-Token"] = session["csrf_token"]
    prefix = "RADAR_TEST_" + (account or role).upper()
    res = body(
        c.post(
            API + "/auth/login",
            json={
                "email": os.environ[prefix + "_EMAIL"],
                "password": os.environ[prefix + "_PASSWORD"],
            },
        )
    )
    require(
        res["viewer"]["role"] == role
        and any(k.name == "__Host-ai_radar" and k.secure for k in c.cookies.jar),
        "account cookie",
    )
    c.headers["X-CSRF-Token"] = res["csrf_token"]
    require(body(get(c, API + "/auth/session"))["viewer"] == res["viewer"], "expired")


def search(c, method):
    data = body(
        c.post(
            API + "/retrieval/search",
            json={"query": os.getenv("RADAR_TEST_QUERY", "container"), "method": method},
        )
    )
    require(data["method"] == method and data["results"], "empty search")


def synthetic(client, report, chat):
    url = API + "/retrieval/search"
    guest = body(get(client, API + "/auth/session"))
    require(
        guest["viewer"] is None and get(client, API + "/statistics").status_code == 401, "guest"
    )
    for token in ("", "invalid"):
        require(
            client.post(
                url, json={"query": "container"}, headers={"X-CSRF-Token": token}
            ).status_code
            == 403,
            "csrf",
        )
    client.headers["X-CSRF-Token"] = guest["csrf_token"]
    search(client, "keyword")
    require(
        client.post(url, json={"query": "container", "method": "hybrid"}).status_code == 403,
        "guest semantic",
    )
    for role in ("user", "admin"):
        client.cookies.clear()
        client.headers.pop("X-CSRF-Token", None)
        login(client, role)
        try:
            stats = get(client, API + "/statistics")
            if role == "admin":
                require(body(stats)["total_items"] > 0, "stats")
            else:
                require(stats.status_code == 403, "admin only")
                search(client, "hybrid")
                if chat:
                    quota = API + "/me/quota"
                    before = body(get(client, quota))
                    require(before["used"] < before["limit"], "quota")
                    started = time.monotonic()
                    response = client.post(
                        API + "/chat/query",
                        json={"query": "Summarize the latest news"},
                        headers={"Accept": "text/event-stream"},
                    )
                    report["chat_ms"] = round(1000 * (time.monotonic() - started))
                    report["quota_used"] = body(get(client, quota))["used"] - before["used"]
                    require(
                        report["quota_used"] == 1
                        and response.status_code == 200
                        and "text/event-stream" in response.headers["content-type"]
                        and re.search(r"event:\s*done", response.text),
                        "stream",
                    )
        finally:
            require(client.post(API + "/auth/logout", json={}).status_code == 204, "logout")
        require(body(get(client, API + "/auth/session"))["viewer"] is None, "logout cookie")


def internal():
    from scripts.backup import storage

    config, client = storage()
    with client:
        require(database(config.sqlite_path) > 0, "empty SQLite")
        path = "/collections/" + config.qdrant_collection
        result = body(client.get(path))["result"]
        require(result["status"] == "green" and result["points_count"] > 0, "vector sample")
        require(
            body(
                client.post(
                    path + "/points/scroll",
                    json={"limit": 1, "with_payload": False, "with_vector": False},
                )
            )["result"]["points"],
            "vector read",
        )


def runtime_image(container, expected, sha):
    require(
        container["State"]["Running"]
        and container["Config"]["Image"] == expected
        and container["Config"]["Labels"]["org.opencontainers.image.revision"] == sha,
        "image",
    )
    require(
        output("docker", "image", "inspect", "--format", "{{.Id}}", expected) == container["Image"],
        "image id",
    )


def check_metrics(client, report):
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    login(client, "admin")
    try:
        data = body(get(client, API + "/metrics"))
        details = body(get(client, API + "/admin/readiness"))
        require(
            data["scope"] == "process"
            and data["counters"]["http_requests_total"]
            and data["gauges"]["repository_items"][""] > 0,
            "process sample",
        )
        checks = {c["name"]: c for c in details["checks"]}
        require(
            details["status"] == "ready"
            and details["fresh"]
            and all(
                checks[k]["healthy"] for k in ("qdrant", "sqlite", "identity", "bm25", "storage")
            ),
            "readiness",
        )
        report["age_seconds"] = details["age_seconds"]
    finally:
        require(client.post(API + "/auth/logout", json={}).status_code == 204, "logout")


def installed(origin, report, rehearsal=None):
    require(origin == private_env()["WEB_PUBLIC_ORIGIN"], "target")
    manifest = json.loads((PRIVATE / "release.json").read_text())
    command = list(COMPOSE)
    if rehearsal:
        # The native container validation job has no credentials for a registry.
        require(
            manifest["version"] == "staging"
            and manifest["sha"] == os.environ["GITHUB_SHA"]
            and os.environ.get("RADAR_STAGING_TEST") == "1"
            and re.fullmatch("s33[a-f0-9]{10}", rehearsal),
            "private rehearsal only",
        )
        command[3] = rehearsal
        command.extend(["-f", "fixtures.yml"])
        images = {"app": "ai-radar:ci", "proxy": "ai-radar-proxy:ci"}
        child = dict(os.environ, RADAR_IMAGE=images["app"], RADAR_PROXY_IMAGE=images["proxy"])
        report.update(mode="rehearsal", sha=manifest["sha"], images=manifest["local_images"])
    else:
        images = release_images(manifest)
        report.update(sha=manifest["sha"], images=images)
        child = compose_env()
    for service, image in images.items():
        cid = output(*command, "ps", "-q", service, env=child)
        (container,) = json.loads(output("docker", "inspect", cid))
        runtime_image(container, image, manifest["sha"])
        if rehearsal:
            require(container["Image"] == manifest["local_images"][service], "image drift")
    output(
        *command,
        "exec",
        "-T",
        "app",
        "python",
        "-m",
        "scripts.verify_deployment",
        "--internal",
        env=child,
        timeout=30,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url")
    parser.add_argument("--rehearsal-project")
    for flag in ("json", "compose", "synthetic", "chat", "internal", "metrics"):
        parser.add_argument("--" + flag, action="store_true")
    args = parser.parse_args()
    if args.internal:
        try:
            internal()
            return 0
        except Exception:
            return 1
    origin = args.base_url
    if not origin or not re.fullmatch(r"https://[a-z0-9.-]+", origin):
        parser.error("use an HTTPS origin")
    if args.rehearsal_project and not (args.metrics and args.compose):
        parser.error("rehearsal requires metrics and compose")
    if args.chat and not args.synthetic:
        parser.error("chat requires synthetic staging")
    if args.synthetic or args.metrics:
        allowed = os.getenv("RADAR_STAGING_ORIGIN") == origin
        if args.compose:
            try:
                release = json.loads((PRIVATE / "release.json").read_text())
                allowed = allowed and release["version"] == "staging"
            except (OSError, ValueError, TypeError, KeyError):
                allowed = False
        if not allowed:
            parser.error("synthetic checks require an explicit staging target")
    start = time.monotonic()
    report = dict(
        mode="synthetic" if args.synthetic or args.metrics else "read-only",
        checks={},
        sha=None,
        images={},
    )
    step = "tls"
    try:
        ca = PRIVATE / "web-ca.crt"
        with httpx.Client(
            base_url=origin,
            verify=ssl.create_default_context(cafile=str(ca) if ca.exists() else None),
            trust_env=False,
            timeout=10,
            follow_redirects=False,
            headers={"Origin": origin},
        ) as client:
            if args.compose:
                step = "images_and_storage"
                installed(origin, report, args.rehearsal_project)
                report["checks"][step] = True
            step = "https_assets_health"
            public(client)
            report["checks"][step] = True
            if args.metrics:
                step = "metrics"
                check_metrics(client, report)
                report["checks"][step] = True
                client.cookies.clear()
                client.headers.pop("X-CSRF-Token", None)
            if args.synthetic:
                step = "roles"
                synthetic(client, report, args.chat)
                report["checks"][step] = True
        report["ok"] = True
    except Exception:
        report["checks"][step] = False
        report.update(ok=False, reason=step + " failed")
    report["elapsed_ms"] = round((time.monotonic() - start) * 1000)
    print(json.dumps(report))
    return int(not report["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
