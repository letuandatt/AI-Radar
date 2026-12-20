import sqlite3

import pytest

from app.services.feedback.migration import migrate
from app.storage.knowledge.identity_store import IdentityStore
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore
from scripts.validate_deployment import credentials, database
from tests.deployment.test_validate_deployment import production as production


@pytest.mark.parametrize(
    "key,value",
    [
        ("WEB_AUTH_MODE", "legacy"),
        ("WEB_USERNAME", "owner"),
        ("WEB_PASSWORD", "secret"),
        ("WEB_HOST", "0.0.0.0"),
        ("WEB_ALLOWED_HOSTS", '["*"]'),
        ("WEB_ORIGINS", '["*"]'),
        ("WEB_PUBLIC_ORIGIN", "http://news.example.org"),
        ("WEB_CSRF_SECRET", "short"),
        ("WEB_PUBLIC_SOURCES", "[]"),
        ("WEB_TRUSTED_PROXY", "false"),
        ("MCP_ENABLED", "true"),
        ("QDRANT_URL", "http://qdrant:6333"),
        ("EMBEDDING_PROVIDER", "cohere"),
        ("LLM_FALLBACK_PROVIDERS", '["groq"]'),
        ("LLM_PRIMARY_PROVIDER", "unknown"),
        ("DIGEST_ENABLED", "true"),
        ("WEB_REGISTRATION_ENABLED", "true"),
        ("WEB_ACCOUNT_MAIL_ENABLED", "true"),
        ("WEB_EMAIL_CALLBACKS_ENABLED", "true"),
        ("SQLITE_PATH", "/tmp/db"),
        ("PYTHONPATH", "/tmp"),
        ("RADAR_HOST", "ai-radar.example.com"),
    ],
)
def test_unsafe_config(production, key, value):
    with pytest.raises(ValueError):
        credentials({**production, key: value})


def test_fresh_legacy_active_and_disabled(tmp_path):
    path = tmp_path / "knowledge.db"
    with pytest.raises(sqlite3.OperationalError):
        database(path)
    assert not path.exists()
    SQLiteKnowledgeStore(path).close()
    store = IdentityStore(path)
    owner = store.bootstrap("operator@example.org", "invalid", 1)
    with pytest.raises(ValueError):
        database(path)
    assert migrate(store, owner).rows == 0
    assert migrate(store, owner, backup=tmp_path / "pre").activated
    assert database(path) == 0
    with store.connection(write=True) as db:
        db.execute("UPDATE accounts SET status='disabled'")
    with pytest.raises(ValueError):
        database(path)
