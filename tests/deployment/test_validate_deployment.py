import secrets
from pathlib import Path

import pytest
from dotenv import dotenv_values

from scripts.validate_deployment import credentials, private_env


@pytest.fixture
def production():
    env = dict(dotenv_values(".env.production.example"))
    env = {k: v.replace("ai-radar.example.com", "news.example.org") for k, v in env.items()}
    env.update(
        WEB_CSRF_SECRET=secrets.token_hex(32),
        QDRANT_API_KEY=secrets.token_hex(32),
        COHERE_API_KEY="",
        WEB_PUBLIC_SOURCES='[{"source_type":"rss","source_name":"Public"}]',
    )
    return env


def test_valid(production):
    credentials(production)


def test_private_only(production, tmp_path):
    f = tmp_path / ".env.production"
    f.write_text("".join(f"{k}={v}\n" for k, v in production.items()))
    f.chmod(0o644)
    with pytest.raises(ValueError):
        private_env(f)
    f.chmod(0o600)
    assert private_env(f) == production
    assert "WEB_CSRF_SECRET=" not in Path(".env.production.example").read_text()
