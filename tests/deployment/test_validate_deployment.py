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


def test_private_sources_reach_registries(production, tmp_path, monkeypatch):
    from app.config.settings import Settings
    from app.fetchers.registry import (
        ConfigBasedGitHubRegistry,
        ConfigBasedHFRegistry,
        ConfigBasedSourceRegistry,
    )

    production.update(
        RSS_SOURCES='[{"name":"feed","url":"https://news.example.org/rss"}]',
        GITHUB_REPOSITORIES='[{"name":"sdk","owner":"team","repo":"sdk"}]',
        HF_SOURCES='[{"name":"data","resource_id":"team/demo","source_type":"dataset"}]',
        ACQUISITION_SCHEDULE_ENABLED="true",
        ACQUISITION_SCHEDULE_TIME="00:00",
        GITHUB_TOKEN=secrets.token_hex(20),
        HF_TOKEN=secrets.token_hex(20),
    )
    path = tmp_path / ".env.production"
    path.write_text("".join(f"{k}={v}\n" for k, v in production.items()))
    path.chmod(0o600)
    for key, value in private_env(path).items():
        monkeypatch.setenv(key, value)
    settings = Settings(_env_file=None)
    assert ConfigBasedSourceRegistry(settings).get_all()[0].name == "feed"
    assert ConfigBasedGitHubRegistry(settings).get_all()[0].repo == "sdk"
    assert ConfigBasedHFRegistry(settings).get_all()[0].resource_id == "team/demo"
    assert production["WEB_PUBLIC_SOURCES"] == '[{"source_type":"rss","source_name":"Public"}]'


def test_discovery_without_static_inputs(production):
    production.update(
        ACQUISITION_SCHEDULE_ENABLED="true",
        GITHUB_DISCOVERY_ENABLED="true",
        GITHUB_DISCOVERY_TOPICS='["llm","agents"]',
        GITHUB_DISCOVERY_MIN_STARS="0",
        GITHUB_DISCOVERY_TRENDING_SINCE="monthly",
        HF_DISCOVERY_ENABLED="true",
        HF_DISCOVERY_PAPERS_DATE="2026-12-20",
        HF_DISCOVERY_PAPERS_LIMIT="10",
        HF_DISCOVERY_TRENDING_LIMIT="5",
    )
    credentials(production)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("ACQUISITION_SCHEDULE_ENABLED", "true"),
        ("RSS_SOURCES", "{}"),
        ("RSS_SOURCES", '[{"name":"feed","url":"https://127.0.0.1/"}]'),
        ("RSS_SOURCES", '[{"name":"feed","url":"https://user:pass@example.org"}]'),
        ("RSS_SOURCES", '[{"name":"feed","url":"http://example.org"}]'),
        ("RSS_SOURCES", '[{"name":"a","url":"https://a.org"},{"name":"a","url":"https://b.org"}]'),
        ("GITHUB_REPOSITORIES", '[{"name":"repo","repo":"demo"}]'),
        ("GITHUB_REPOSITORIES", '[{"name":"a","owner":"team","repo":"../demo"}]'),
        ("HF_SOURCES", '[{"name":"data","resource_id":"team/demo","source_type":"other"}]'),
        ("HF_DISCOVERY_ENABLED", "yes"),
        ("GITHUB_DISCOVERY_TOPICS", '["bad topic"]'),
        ("GITHUB_DISCOVERY_TRENDING_SINCE", "yearly"),
        ("HF_DISCOVERY_PAPERS_LIMIT", "0"),
        ("HF_DISCOVERY_PAPERS_DATE", "2026-02-29"),
        ("GITHUB_TOKEN", "placeholder"),
        ("HF_UNKNOWN", "true"),
        ("WEB_REGISTRATION_ENABLED", "true"),
    ],
)
def test_reject_unsafe_or_invalid_inputs(production, key, value):
    with pytest.raises(ValueError):
        credentials({**production, key: value})
