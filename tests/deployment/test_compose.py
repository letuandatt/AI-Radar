"""Static guards run even on hosts without a Docker daemon."""

from pathlib import Path

import yaml


def test_private_storage_and_proxy():
    config = yaml.safe_load(Path("docker-compose.yml").read_text())
    services = config["services"]
    assert config["networks"]["storage"]["internal"]
    db = services["qdrant"]
    assert db["image"] == "qdrant/qdrant:v1.19.1"
    assert "ports" not in db
    assert db["volumes"] == ["qdrant_data:/qdrant/storage"]
    app = services["app"]
    assert app["volumes"] == ["app_data:/var/lib/ai-radar"]
    assert app["read_only"] and services["proxy"]["read_only"]
    assert services["proxy"]["network_mode"] == "service:app"
    assert app["ports"] == ["127.0.0.1:${RADAR_PORT:-8080}:8080"]
    assert app["environment"]["WEB_AUTH_MODE"] == "accounts"
    assert app["environment"]["WEB_HOST"] == "127.0.0.1"
    dev = yaml.safe_load(Path("docker-compose.dev.yml").read_text())["services"]["qdrant"]
    assert dev["volumes"] == ["./qdrant_storage:/qdrant/storage"]
    assert dev["ports"] == ["127.0.0.1:6333:6333"]


def test_allowlisted_build_context():
    rules = Path(".dockerignore").read_text().splitlines()
    assert rules[1] == "**"
    for pattern in ("!app/**/*.py", "!app/templates/email/*.jinja2", "**/.env*", "**/*.db*"):
        assert pattern in rules
    dockerfile = Path("Dockerfile").read_text()
    assert "COPY . " not in dockerfile
    assert "USER 10001:10001" in dockerfile.rsplit("FROM ", 1)[-1]
    assert "COPY --from=web /web/dist/" in dockerfile
