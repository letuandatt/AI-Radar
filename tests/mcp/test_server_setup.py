import pytest

from app.mcp.config import MCPConfig
from app.mcp.readonly import RepositoryConfig, RepositoryUnavailable, open_readonly_repository
from tests.services.notification.test_config import settings


@pytest.mark.parametrize(
    "options",
    [
        {"host": "0.0.0.0", "auth_token": "abc"},
        {"host": "localhost"},
        {"host": "::"},
        {"port": 0},
        {"port": 65536},
        {"transport": "sse"},
        {"transport": "streamable-http"},
        {"transport": "streamable-http", "auth_token": " "},
        {"allowed_origins": ["https://outside.test"]},
        {"allowed_origins": ["http://localhost/path"]},
    ],
)
def test_reject(options):
    with pytest.raises(ValueError):
        MCPConfig(_env_file=None, **options)


def test_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        'MCP_ENABLED=true\nMCP_ALLOWED_SOURCE_NAMES=["news"]\n'
        "MCP_TRANSPORT=streamable-http\nMCP_AUTH_TOKEN=dummy\nMCP_PORT=8000\n"
    )
    c = MCPConfig()
    assert c.allowed_source_names == ("news",) and c.authority == "127.0.0.1:8000"
    assert "dummy" not in str(c.model_dump())
    assert not any(k.startswith("mcp_") for k in settings().model_dump())


@pytest.mark.parametrize("exists", [True, False])
def test_no_schema_creation(tmp_path, exists):
    db = tmp_path / "new.db"
    if exists:
        db.touch()
    with pytest.raises(RepositoryUnavailable):
        with open_readonly_repository(MCPConfig(), RepositoryConfig(sqlite_path=db)):
            pytest.fail()
    assert db.exists() == exists and (not exists or db.stat().st_size == 0)
