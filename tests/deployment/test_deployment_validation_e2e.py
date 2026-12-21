"""Native CI only. No production credentials, cloud, public DNS or paid model calls."""

import hashlib
import io
import json
import os
import secrets
import shutil
import ssl
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import yaml

from app.version import VERSION
from scripts.restore import verify
from scripts.validate_deployment import private_env, release_images, validate_config
from scripts.verify_deployment import API, login, public, runtime_image, synthetic
from tests.deployment.resources import exercise
from tests.deployment.staging_seed import INTERNAL, PUBLIC

ROOT = Path(__file__).resolve().parents[2]
HOST = "radar.example.org"
ORIGIN = "https://" + HOST
OLLAMA = """
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import time
class Handler(BaseHTTPRequestHandler):
    def result(self,obj):
        data=json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        self.result({"models":[{"name":"nomic-embed-text-v2-moe"}]})
    def do_POST(self):
        payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path=="/api/embed":
            self.result({"embeddings":[[1.0]+[0.0]*767]})
            return
        assert self.path=="/api/chat"
        # Controlled service time keeps the request in flight across a stats sample.
        time.sleep(2.5)
        if "normalized_query" in json.dumps(payload.get("format",{})):
            data=dict(normalized_query="container",keywords=["container"],confidence=0.9)
        else:
            data=dict(answer="",citation_ids=[],confidence=0.0,insufficient_context=True)
        self.result(dict(model="qwen3:4b",created_at="2026-12-20T00:00:00Z",done=True,
                    message=dict(role="assistant",content=json.dumps(data)),done_reason="stop",
                    prompt_eval_count=32,eval_count=8))
HTTPServer(("0.0.0.0",11434),Handler).serve_forever()
"""


def certs(folder):
    folder.mkdir(mode=0o700)

    def openssl(*args):
        subprocess.run(["openssl", *args], check=True, capture_output=True, cwd=folder)

    for name, dns in (("web", HOST), ("qdrant", "qdrant")):
        openssl(
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "3",
            "-subj",
            "/CN=" + name + " CA",
            "-keyout",
            name + "-ca.key",
            "-out",
            name + "-ca.crt",
        )
        openssl(
            "req",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-subj",
            "/CN=" + dns,
            "-keyout",
            name + ".key",
            "-out",
            name + ".csr",
        )
        (folder / "extensions").write_text("subjectAltName=DNS:" + dns + "\n")
        openssl(
            "x509",
            "-req",
            "-in",
            name + ".csr",
            "-CA",
            name + "-ca.crt",
            "-CAkey",
            name + "-ca.key",
            "-CAcreateserial",
            "-days",
            "2",
            "-extfile",
            "extensions",
            "-out",
            name + ".crt",
        )
        # Isolated temp parent is 0700. Only these leaf keys are bind mounted.
        (folder / (name + ".key")).chmod(0o444)


def identities(client, monkeypatch):
    assert client.get("/admin/accounts").status_code == 200
    assert (
        client.get(
            API + "/knowledge/" + PUBLIC,
            headers={
                "X-Forwarded-Proto": "http",
                "X-Forwarded-Host": "attacker.invalid",
                "Forwarded": "proto=http",
            },
        ).status_code
        == 200
    )
    assert client.get(API + "/knowledge/" + INTERNAL).status_code == 404
    assert (
        client.get(API + "/health", headers={"Origin": "https://other.example.org"}).status_code
        == 403
    )
    synthetic(client, {}, False)
    url = API + "/knowledge/" + PUBLIC + "/feedback"
    for user in ("alice", "bob", "owner"):
        client.cookies.clear()
        role = "admin" if user == "owner" else "user"
        monkeypatch.setenv("RADAR_TEST_" + role.upper() + "_EMAIL", user + "@example.org")
        login(client, role)
        if user == "alice":
            assert client.put(url, json={"rating": "useful"}).json()["rating"] == "useful"
        if user == "bob":
            assert client.get(url).json()["rating"] is None
        if user == "owner":
            assert client.get(url).json()["rating"] == "useful"
            assert client.get(API + "/knowledge/" + INTERNAL).status_code == 200
        assert client.post(API + "/auth/logout", json={}).status_code == 204


@pytest.mark.integration
@pytest.mark.skipif(os.getenv("RADAR_STAGING_TEST") != "1", reason="disposable Linux runner only")
def test_rehearsal(tmp_path, monkeypatch):
    project = "s33" + uuid4().hex[:10]
    images = {"app": "ai-radar:ci", "proxy": "ai-radar-proxy:ci"}
    for name in ("docker-compose.yml", "docker-compose.prod.yml"):
        shutil.copy(ROOT / name, tmp_path / name)
    certs(tmp_path / ".deploy")
    password = secrets.token_urlsafe(25)
    marker = "S33_PRIVATE_MARKER" + secrets.token_hex(24)
    key = secrets.token_hex(32)
    envfile = tmp_path / ".env.production"
    envfile.write_text(
        (ROOT / ".env.production.example")
        .read_text()
        .replace("ai-radar.example.com", HOST)
        .replace(
            "WEB_PUBLIC_SOURCES=[]",
            'WEB_PUBLIC_SOURCES=[{"source_type":"rss","source_name":"Public"}]',
        )
        + f"COHERE_API_KEY=\nWEB_CSRF_SECRET={marker}\nQDRANT_API_KEY={key}\n"
    )
    envfile.chmod(0o600)
    env = private_env(envfile)
    manifest = dict(
        sha=os.environ["GITHUB_SHA"],
        version="staging",
        compose="2.40.0",
        images={
            cpu: dict(app="sha256:" + "a" * 64, proxy="sha256:" + "b" * 64)
            for cpu in ("amd64", "arm64")
        },
    )
    pins = release_images(manifest)
    variables = dict(
        os.environ,
        SMOKE_PASSWORD=password,
        RADAR_IMAGE=pins["app"],
        RADAR_PROXY_IMAGE=pins["proxy"],
    )
    for name, account in (("USER", "alice"), ("ADMIN", "owner")):
        monkeypatch.setenv("RADAR_TEST_" + name + "_EMAIL", account + "@example.org")
        monkeypatch.setenv("RADAR_TEST_" + name + "_PASSWORD", password)
    base = [
        "docker",
        "compose",
        "-p",
        project,
        "--env-file",
        ".env.production",
        "-f",
        "docker-compose.yml",
        "-f",
        "docker-compose.prod.yml",
    ]

    def dc(*args, data=None, ok=True):
        proc = subprocess.run(
            [*base, *args],
            cwd=tmp_path,
            env=variables,
            input=data,
            capture_output=True,
            timeout=140,
        )
        if ok and proc.returncode:
            err = proc.stderr.decode(errors="replace")
            for secret in (key, password, marker, variables.get("NEW_PASSWORD", "unused")):
                err = err.replace(secret, "***")
            pytest.fail("Compose " + args[0] + " failed: " + err[-1200:])
        return proc

    config = json.loads(dc("config", "--format", "json").stdout)
    validate_config(config["services"], env, pins)
    assert config["networks"]["storage"]["internal"]
    # Exercise the exact native CI images. No GHCR credentials enter the runner.
    variables.update(RADAR_IMAGE=images["app"], RADAR_PROXY_IMAGE=images["proxy"])
    (tmp_path / "fixtures.yml").write_text(
        yaml.safe_dump(
            {
                "services": {
                    "ollama": {"image": images["app"], "entrypoint": ["python", "-c", OLLAMA]}
                }
            }
        )
    )
    base += ["-f", "fixtures.yml"]
    run = ["run", "--rm", "--no-deps", "-T", "--entrypoint", "python"]
    check = ["exec", "-T", "app", "python", "-m", "scripts.verify_deployment", "--internal"]
    ca = ssl.create_default_context(cafile=str(tmp_path / ".deploy/web-ca.crt"))

    manifest["local_images"] = {
        name: subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True
        ).strip()
        for name, image in images.items()
    }
    (tmp_path / ".deploy/release.json").write_text(json.dumps(manifest))

    samples = dict(
        sha=manifest["sha"],
        version=VERSION,
        public_id=PUBLIC,
        internal_id=INTERNAL,
        points=2,
        reserve_bytes=1048576,
        query="container",
        synthetic=True,
        allow_one_chat=True,
        private_digest="2026-12-01",
    )
    (tmp_path / ".deploy/verification.json").write_text(json.dumps(samples))

    def candidate(module, *options):
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts." + module,
                "--manifest",
                ".deploy/release.json",
                "--base-url",
                ORIGIN,
                "--strict",
                "--json",
                *options,
            ],
            cwd=tmp_path,
            capture_output=True,
            timeout=105,
            env=dict(
                os.environ,
                PYTHONPATH=str(ROOT),
                RADAR_STAGING_ORIGIN=ORIGIN,
                RADAR_TEST_USER_EMAIL="alice@example.org",
                RADAR_TEST_USER_B_EMAIL="bob@example.org",
                RADAR_TEST_USER_B_PASSWORD=password,
            ),
        )
        if proc.returncode and not proc.stdout:
            pytest.fail("candidate command produced no report")
        result = json.loads(proc.stdout)
        assert not any(
            s.encode() in proc.stdout + proc.stderr
            for s in (password, key, marker, "example.org", "S34_SECRET")
        )
        print(
            "S35",
            module,
            result["mode"],
            [(c["id"], c["status"], c["duration_ms"]) for c in result["checks"]],
        )
        assert proc.returncode == 0 and result["ok"]

    def verifier(expected):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.verify_deployment",
                "--base-url",
                ORIGIN,
                "--compose",
                "--metrics",
                "--json",
                "--rehearsal-project",
                project,
            ],
            cwd=tmp_path,
            capture_output=True,
            timeout=65,
            env=dict(os.environ, PYTHONPATH=str(ROOT), RADAR_STAGING_ORIGIN=ORIGIN),
        )
        report = json.loads(result.stdout)
        assert result.returncode == expected, report
        assert report["ok"] == (expected == 0)
        if expected == 0:
            assert report["checks"]["metrics"]

    def await_state(client, expected):
        end = time.monotonic() + 25
        while time.monotonic() < end:
            response = client.get(API + "/ready")
            assert client.get(API + "/health").json() == {"status": "ok"}
            if response.json() == {"status": expected}:
                assert response.status_code == (503 if expected == "unavailable" else 200)
                return datetime.now(UTC).isoformat()
            time.sleep(0.3)
        pytest.fail("readiness transition timed out: " + expected)

    def start():
        dc("up", "-d", "--wait", "--wait-timeout", "90", "app", "proxy")
        with httpx.Client(
            base_url=ORIGIN, verify=ca, trust_env=False, headers={"Origin": ORIGIN}
        ) as c:
            public(c)
        dc(*check)
        for name, image in images.items():
            cid = dc("ps", "-q", name).stdout.strip().decode()
            (container,) = json.loads(subprocess.check_output(["docker", "inspect", cid]))
            runtime_image(container, image, manifest["sha"])

    try:
        dc("up", "-d", "qdrant", "ollama")
        dc(*run, "app", "/opt/radar/probe.py", "wait")
        dc(*run, "app", "-m", "scripts.validate_deployment", "--runtime")
        fresh = dc(
            *run, "app", "-m", "scripts.validate_deployment", "--runtime", "--active", ok=False
        )
        assert fresh.returncode != 0
        code = (ROOT / "tests/deployment/seed.py").read_text().split("if __name__")[0]
        code += (ROOT / "tests/deployment/staging_seed.py").read_text() + "\npopulate(seed)\n"
        dc(*run, "-e", "SMOKE_PASSWORD", "app", "-", data=code.encode())
        dc(*run, "app", "-m", "scripts.validate_deployment", "--runtime", "--active")
        start()
        with httpx.Client(
            base_url=ORIGIN, verify=ca, trust_env=False, headers={"Origin": ORIGIN}
        ) as c:
            identities(c, monkeypatch)
        verifier(0)
        exercise(dc, ORIGIN, ca)
        candidate("production_check", "--online", "--first-install", "--rehearsal-project", project)
        candidate("verify_production")
        candidate("verify_production", "--synthetic", "--chat")
        with httpx.Client(
            base_url=ORIGIN, verify=ca, trust_env=False, headers={"Origin": ORIGIN}
        ) as c:
            failure = datetime.now(UTC).isoformat()
            dc("stop", "qdrant")
            detected = await_state(c, "unavailable")
            verifier(1)
            restarting = datetime.now(UTC).isoformat()
            dc("start", "qdrant")
            recovered = await_state(c, "ready")
            print("S34 readiness", failure, detected, restarting, recovered)
            verifier(0)
            dc(
                "exec",
                "-T",
                "app",
                "python",
                "-c",
                "import os;os.unlink(os.environ['BM25_INDEX_PATH'])",
            )
            await_state(c, "degraded")
            assert c.get("/").status_code == 200
            token = c.get(API + "/auth/session").json()["csrf_token"]
            assert (
                c.post(
                    API + "/retrieval/search",
                    headers={"X-CSRF-Token": token},
                    json={"query": "container", "method": "keyword"},
                ).status_code
                == 503
            )
        dc("stop", "proxy", "app")
        start()
        verifier(0)
        with httpx.Client(
            base_url=ORIGIN, verify=ca, trust_env=False, headers={"Origin": ORIGIN}
        ) as c:
            token = c.get(API + "/auth/session").json()["csrf_token"]
            assert c.post(
                API + "/retrieval/search",
                headers={"X-CSRF-Token": token},
                json={"query": "container", "method": "keyword"},
            ).json()["results"]
        print("S34 BM25 degraded, rebuilt and verified")
        dc("stop", "proxy", "app")
        backup = dc(
            *run, "app", "-m", "scripts.backup", "--capture", data=json.dumps(manifest).encode()
        )
        result = verify(io.BytesIO(backup.stdout))
        assert result["points"] == 2 and result["counts"]["accounts"] == 3
        assert "scheduler.json" in result["files"]
        start()
        before = dc("exec", "-T", "app", "python", "-m", "scripts.backup", "--schema").stdout
        then = time.monotonic()
        dc("stop", "proxy", "app")
        variables["RADAR_IMAGE"] = images["proxy"]
        dc("up", "-d", "--no-deps", "--force-recreate", "app")
        assert dc("exec", "-T", "app", "python", "/opt/radar/probe.py", "live", ok=False).returncode
        variables["RADAR_IMAGE"] = images["app"]
        start()
        assert (
            dc("exec", "-T", "app", "python", "-m", "scripts.backup", "--schema").stdout == before
        )
        print("S33 rollback through verified HTTPS seconds", round(time.monotonic() - then, 2))
        candidate("verify_production", "--synthetic")
        logs = dc("logs").stdout
        assert b'"event":"request_complete"' in logs
        assert b"S34_SECRET" not in logs
        for secret in (key, password, marker):
            if secret.encode() in logs:
                pytest.fail("private marker in logs")
        # Restore to a second Compose project, keeping the original volumes untouched.
        restore_start = time.monotonic()
        dc("stop", "app", "proxy")
        source = project
        project = "s33" + uuid4().hex[:10]
        base[3] = project
        try:
            variables["RECOVERY_PLAN"] = json.dumps(
                dict(
                    archive="backup.tar",
                    sha256=hashlib.sha256(backup.stdout).hexdigest(),
                    created=result["created"],
                    release_sha=manifest["sha"],
                    sample_ids=[PUBLIC, INTERNAL],
                )
            )
            variables["NEW_PASSWORD"] = secrets.token_urlsafe(28)
            monkeypatch.setenv("RADAR_TEST_ADMIN_PASSWORD", variables["NEW_PASSWORD"])
            envfile.write_text(envfile.read_text().replace(marker, secrets.token_hex(32)))
            dc("up", "-d", "qdrant", "ollama")
            dc(*run, "app", "/opt/radar/probe.py", "wait")
            fixture = (ROOT / "tests/deployment/recovery_fixture.py").read_text()
            dc(
                *run,
                "-e",
                "RECOVERY_PLAN",
                "-e",
                "NEW_PASSWORD",
                "app",
                "-c",
                fixture,
                data=backup.stdout,
            )
            start()
            verifier(0)
            candidate("verify_production", "--synthetic")
            print("S35 clean volume recovery seconds", round(time.monotonic() - restore_start, 2))
        finally:
            dc("down", "-v", "--remove-orphans", ok=False)
            base[3] = source
    finally:
        dc("down", "-v", "--remove-orphans", ok=False)
