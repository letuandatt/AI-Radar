"""Fail closed before pulling a release. Never print rendered Compose or exceptions."""

import argparse
import ipaddress
import json
import os
import platform
import re
import shutil
import sqlite3
import stat
import subprocess
from datetime import date, time
from pathlib import Path

PRIVATE = Path(".deploy")
ENV = Path(".env.production")
COMPOSE = [
    "docker",
    "compose",
    "-p",
    "ai-radar",
    "--env-file",
    str(ENV),
    "-f",
    "docker-compose.yml",
    "-f",
    "docker-compose.prod.yml",
]
ARCH = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())
DIGEST = r"sha256:[0-9a-f]{64}"
VERSION = r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}"
IMAGES = {"app": "ghcr.io/letuandatt/ai-radar", "proxy": "ghcr.io/letuandatt/ai-radar-proxy"}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def release_images(data, arch=ARCH):
    require(re.fullmatch("[0-9a-f]{40}", data["sha"]), "revision")
    require(data["version"] == "staging" or re.fullmatch(VERSION, data["version"]), "version")
    require(re.fullmatch(r"v?\d+\.\d+\.\d+.*", data["compose"]), "compose")
    for cpu in ("amd64", "arm64"):
        for service in IMAGES:
            require(re.fullmatch(DIGEST, data["images"][cpu][service]), "digest")
    return {name: repo + "@" + data["images"][arch][name] for name, repo in IMAGES.items()}


SOURCE_FIELDS = {
    "RSS_SOURCES": {"name", "url"},
    "GITHUB_REPOSITORIES": {"name", "owner", "repo"},
    "HF_SOURCES": {"name", "resource_id", "source_type"},
}
DISCOVERY_FLAGS = {"GITHUB_DISCOVERY_ENABLED", "HF_DISCOVERY_ENABLED"}
DISCOVERY_LIMITS = {
    "GITHUB_DISCOVERY_MIN_STARS": 0,
    "HF_DISCOVERY_PAPERS_LIMIT": 1,
    "HF_DISCOVERY_TRENDING_LIMIT": 1,
}
SOURCE_TOKENS = ("GITHUB_TOKEN", "HF_TOKEN")


def check_feed(value):
    from pydantic import HttpUrl

    url = HttpUrl(value)
    host = (url.host or "").strip("[]").rstrip(".")
    require(
        url.scheme == "https"
        and not url.username
        and not url.password
        and not re.search(r"[\s\\]", value)
        and not url.fragment,
        "feed URL",
    )
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        require(
            "." in host and not host.endswith((".local", ".localhost", ".internal")), "feed host"
        )
    else:
        require(address.is_global and not address.is_multicast, "feed address")


def acquisition(env):
    """Validate the private input registries independently of the web publication policy."""
    configured = False
    segment = r"(?!\.{1,2}$)[a-zA-Z0-9_.-]+"
    for key, fields in SOURCE_FIELDS.items():
        entries = json.loads(env.get(key, "[]"))
        require(isinstance(entries, list), "source list")
        names = set()
        for item in entries:
            require(
                isinstance(item, dict)
                and item.keys() == fields
                and all(
                    isinstance(v, str) and v and v == v.strip() and v.isprintable()
                    for v in item.values()
                ),
                "source fields",
            )
            require(item["name"] not in names, "duplicate source")
            names.add(item["name"])
            if key == "RSS_SOURCES":
                check_feed(item["url"])
            elif key == "GITHUB_REPOSITORIES":
                require(
                    re.fullmatch(r"[a-zA-Z0-9-]+", item["owner"])
                    and re.fullmatch(segment, item["repo"]),
                    "repository",
                )
            else:
                parts = item["resource_id"].split("/")
                require(
                    item["source_type"] in {"dataset", "model"}
                    and len(parts) <= 2
                    and all(re.fullmatch(segment, part) for part in parts),
                    "HF source",
                )
            configured = True
    for flag in DISCOVERY_FLAGS:
        require(env.get(flag, "false") in {"true", "false"}, "discovery flag")
        configured |= env.get(flag) == "true"
    for key, minimum in DISCOVERY_LIMITS.items():
        if key in env:
            require(
                re.fullmatch("[0-9]+", env[key]) and int(env[key]) >= minimum, "discovery limit"
            )
    topics = json.loads(env.get("GITHUB_DISCOVERY_TOPICS", "[]"))
    require(
        isinstance(topics, list)
        and all(isinstance(t, str) and re.fullmatch("[a-z0-9-]+", t) for t in topics),
        "discovery topics",
    )
    require(
        env.get("GITHUB_DISCOVERY_TRENDING_SINCE", "weekly") in {"daily", "weekly", "monthly"},
        "trending period",
    )
    if "HF_DISCOVERY_PAPERS_DATE" in env:
        day = env["HF_DISCOVERY_PAPERS_DATE"]
        require(date.fromisoformat(day).isoformat() == day, "paper date")
    if "ACQUISITION_SCHEDULE_TIME" in env:
        clock = env["ACQUISITION_SCHEDULE_TIME"]
        require(re.fullmatch(r"\d\d:\d\d(:\d\d)?", clock) and time.fromisoformat(clock), "schedule")
    require(env["ACQUISITION_SCHEDULE_ENABLED"] == "false" or configured, "schedule needs inputs")


def credentials(env):
    from app.api.config import PublicSource

    host = env["RADAR_HOST"]
    require(
        re.fullmatch(r"(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,63}", host)
        and host != "ai-radar.example.com",
        "domain",
    )
    origin = "https://" + host
    fixed = dict(
        WEB_HOST="127.0.0.1",
        WEB_PORT="8000",
        WEB_ENABLED="true",
        WEB_AUTH_MODE="accounts",
        WEB_TRUSTED_PROXY="true",
        WEB_PUBLIC_ORIGIN=origin,
        QDRANT_URL="https://qdrant:6333",
        QDRANT_CA_CERT="/run/qdrant-ca.crt",
        LOG_FORMAT="json",
        METRICS_ENABLED="true",
    )
    require(all(env[k] == v for k, v in fixed.items()), "bindings")
    require(
        json.loads(env["WEB_ALLOWED_HOSTS"]) == [host]
        and json.loads(env["WEB_ORIGINS"]) == [origin],
        "origin",
    )
    sources = json.loads(env["WEB_PUBLIC_SOURCES"])
    require(isinstance(sources, list) and sources, "approve a public source")
    for source in sources:
        PublicSource.model_validate(source)
    for key in (
        "WEB_DOCS_ENABLED",
        "WEB_REGISTRATION_ENABLED",
        "WEB_ACCOUNT_MAIL_ENABLED",
        "WEB_EMAIL_CALLBACKS_ENABLED",
        "ACQUISITION_RUN_ON_STARTUP",
        "MCP_ENABLED",
        "DIGEST_ENABLED",
        "ZALO_WEBHOOK_ENABLED",
    ):
        require(env[key] == "false", "unsafe feature")
    require(
        env["ACQUISITION_SCHEDULE_ENABLED"] in {"true", "false"}
        and env["NOTIFICATION_ENABLED_CHANNELS"] == "[]",
        "jobs",
    )
    allowed = set(fixed) | {
        *SOURCE_FIELDS,
        *DISCOVERY_FLAGS,
        *DISCOVERY_LIMITS,
        *SOURCE_TOKENS,
        "GITHUB_DISCOVERY_TOPICS",
        "GITHUB_DISCOVERY_TRENDING_SINCE",
        "HF_DISCOVERY_PAPERS_DATE",
        "RADAR_HOST",
        "WEB_ALLOWED_HOSTS",
        "WEB_ORIGINS",
        "WEB_PUBLIC_SOURCES",
        "WEB_DOCS_ENABLED",
        "WEB_REGISTRATION_ENABLED",
        "WEB_ACCOUNT_MAIL_ENABLED",
        "WEB_EMAIL_CALLBACKS_ENABLED",
        "WEB_MAIL_TRACKING_DISABLED",
        "WEB_CSRF_SECRET",
        "MCP_ENABLED",
        "DIGEST_ENABLED",
        "NOTIFICATION_ENABLED_CHANNELS",
        "ZALO_WEBHOOK_ENABLED",
        "ACQUISITION_RUN_ON_STARTUP",
        "ACQUISITION_SCHEDULE_ENABLED",
        "ACQUISITION_SCHEDULE_TIME",
        "LLM_PRIMARY_PROVIDER",
        "LLM_FALLBACK_PROVIDERS",
        "EMBEDDING_PROVIDER",
        "OLLAMA_BASE_URL",
        "OLLAMA_MODEL",
        "GROQ_MODEL",
        "COHERE_API_KEY",
        "GROQ_API_KEY",
        "QDRANT_API_KEY",
    }
    require(set(env) <= allowed, "unexpected overrides")
    acquisition(env)
    keys = ["QDRANT_API_KEY", "WEB_CSRF_SECRET", *(k for k in SOURCE_TOKENS if env.get(k))]
    fallback = json.loads(env["LLM_FALLBACK_PROVIDERS"])
    require(isinstance(fallback, list), "providers")
    chain = [env["LLM_PRIMARY_PROVIDER"], *fallback]
    require(set(chain) <= {"ollama", "groq"} and len(chain) == len(set(chain)), "providers")
    require(env["EMBEDDING_PROVIDER"] in {"ollama", "cohere"}, "embedding")
    if "groq" in chain:
        keys.append("GROQ_API_KEY")
    if env["EMBEDDING_PROVIDER"] == "cohere":
        keys.append("COHERE_API_KEY")
    require(
        "COHERE_API_KEY" in env
        and all(k in env for k in keys)
        and len({env[k] for k in keys}) == len(keys),
        "credentials",
    )
    for key in keys:
        value = env[key]
        require(
            len(value) >= (32 if key in keys[:2] else 16)
            and len(set(value)) >= 8
            and not re.search(r"example|placeholder|changeme|\s|\$", value, re.I),
            "credential",
        )


def private_env(path=ENV):
    from dotenv import dotenv_values

    require(
        stat.S_ISREG(path.lstat().st_mode)
        and stat.S_IMODE(path.stat().st_mode) == 0o600
        and path.stat().st_uid == os.geteuid(),
        "private env",
    )
    env = dict(dotenv_values(path, interpolate=False))
    credentials(env)
    return env


def validate_config(services, env, images):
    require(set(services) == {"app", "proxy", "qdrant"}, "services")
    for service, s in services.items():
        require(
            not s.get("build")
            and not s.get("privileged")
            and s.get("restart") == "unless-stopped"
            and s["logging"]["options"] == {"max-size": "10m", "max-file": "5"},
            "policy",
        )
        if service != "app":
            require(not s.get("ports"), "published port")
        if service in images:
            require(
                s["image"] == images[service]
                and s["read_only"]
                and s["tmpfs"]
                and "no-new-privileges:true" in s["security_opt"],
                "runtime policy",
            )
    app, proxy, q = (services[k] for k in ("app", "proxy", "qdrant"))
    (port,) = app["ports"]
    require(
        (port["host_ip"], str(port["published"]), port["target"]) == ("127.0.0.1", "443", 8443),
        "edge port",
    )
    require(
        app["environment"] == env
        and proxy["environment"] == {"RADAR_HOST": env["RADAR_HOST"]}
        and proxy["network_mode"] == "service:app",
        "environment",
    )
    require(
        set(q["networks"]) == {"storage"}
        and q["image"] == "qdrant/qdrant:v1.19.1"
        and q["environment"]["QDRANT__SERVICE__API_KEY"] == env["QDRANT_API_KEY"]
        and q["environment"]["QDRANT__SERVICE__ENABLE_TLS"] == "true",
        "storage",
    )


def output(*args, **kw):
    return subprocess.run(args, check=True, capture_output=True, text=True, **kw).stdout.strip()


def compose_env():
    data = json.loads((PRIVATE / "release.json").read_text())
    images = release_images(data)
    return dict(os.environ, RADAR_IMAGE=images["app"], RADAR_PROXY_IMAGE=images["proxy"])


def preflight():
    env = private_env()
    data = json.loads((PRIVATE / "release.json").read_text())
    require(
        data["sha"] == output("git", "rev-parse", "HEAD")
        and not output("git", "status", "--porcelain", "--untracked-files=no"),
        "checkout",
    )
    require(shutil.disk_usage(".").free > 2 * 1024**3, "free space")
    for service, host in (("web", env["RADAR_HOST"]), ("qdrant", "qdrant")):
        cert, key = PRIVATE / (service + ".crt"), PRIVATE / (service + ".key")
        require(
            stat.S_IMODE(key.lstat().st_mode) in {0o400, 0o600, 0o440, 0o640}
            and not key.is_symlink(),
            "key permissions",
        )
        ca = PRIVATE / (service + "-ca.crt")
        opts = ["-CAfile", str(ca)] if ca.exists() else []
        output("openssl", "verify", *opts, "-verify_hostname", host, str(cert))
        output("openssl", "x509", "-in", cert, "-checkend", "86400", "-noout")
        require(
            output("openssl", "x509", "-in", cert, "-noout", "-pubkey")
            == output("openssl", "pkey", "-in", key, "-pubout", "-passin", "pass:"),
            "key pair",
        )
    version = output("docker", "compose", "version", "--short")
    require(tuple(map(int, re.findall(r"\d+", version)[:3])) >= (2, 24, 4), "compose version")
    child = compose_env()
    output(*COMPOSE, "config", "-q", env=child)
    config = json.loads(output(*COMPOSE, "config", "--format", "json", env=child))
    require(config["networks"]["storage"]["internal"], "storage network")
    validate_config(config["services"], env, release_images(data))


def database(path):
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        require(
            db.execute(
                "SELECT 1 FROM identity_state i JOIN accounts a ON i.owner_id=a.id "
                "WHERE i.activated_at IS NOT NULL AND a.role='admin' AND a.status='active'"
            ).fetchone()
            and not db.execute("SELECT 1 FROM user_feedback").fetchone(),
            "activation",
        )
        return db.execute("SELECT count(*) FROM knowledge_objects").fetchone()[0]


def runtime(active):
    import httpx

    from app.api.config import WebConfig
    from app.config.settings import Settings

    require(os.getuid() == 10001, "uid")
    settings = Settings(_env_file=None)
    WebConfig(_env_file=None)
    subprocess.run(["python", "/opt/radar/probe.py", "storage"], check=True, capture_output=True)
    if "ollama" in (*settings.provider_order, settings.embedding_provider):
        result = httpx.get(
            settings.ollama_base_url.rstrip("/") + "/api/tags", timeout=5, trust_env=False
        )
        require(isinstance(result.raise_for_status().json()["models"], list), "ollama")
    if active:
        database(settings.sqlite_path)
        subprocess.run(
            ["python", "/opt/radar/probe.py", "wait"], check=True, capture_output=True, timeout=45
        )


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--production", action="store_true")
    modes.add_argument("--runtime", action="store_true")
    parser.add_argument("--active", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        if args.production:
            preflight()
        else:
            runtime(args.active)
    except Exception:
        print('{"ok":false,"reason":"deployment preflight failed"}')
        return 1
    print('{"ok":true}')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
