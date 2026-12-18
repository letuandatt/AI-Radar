import subprocess
import sys
from uuid import uuid4

import pytest

from tests.mcp.conftest import NAMES, process_env, session_for, snapshot


def run(db, **env):
    return subprocess.run(
        [sys.executable, "-m", "scripts.mcp_server"],
        cwd=db.parent,
        env=process_env(db, **env),
        capture_output=True,
        timeout=20,
        input=b"",
    )


@pytest.mark.parametrize(
    ("args", "status", "reason"),
    [
        ({"MCP_ENABLED": "false", "MCP_PORT": "bad", "MCP_TRANSPORT": "http"}, 0, "disabled"),
        ({"MCP_TRANSPORT": "streamable-http", "MCP_AUTH_TOKEN": ""}, 2, "invalid_mcp"),
        (
            {"MCP_HOST": "0.0.0.0", "MCP_TRANSPORT": "streamable-http", "MCP_AUTH_TOKEN": "dummy"},
            2,
            "invalid_mcp",
        ),
        ({}, 1, "repository_unavailable"),
    ],
)
def test_preflight(tmp_path, args, status, reason):
    result = run(tmp_path / "missing.db", **args)
    assert result.returncode == status and not result.stdout
    assert reason in result.stderr.decode() and not list(tmp_path.iterdir())


async def test_stdio(database):
    before = snapshot(database.parent)
    async with session_for(database) as client:
        assert {tool.name for tool in (await client.list_tools()).tools} == NAMES
        for name, params, key, value in [
            ("list_recent_items", {}, "items", []),
            ("get_knowledge_item", {"item_id": str(uuid4())}, "found", False),
            ("search_knowledge", {"query": "llama"}, "total_matches", 0),
        ]:
            result = await client.call_tool(name, params)
            assert not result.isError and result.structuredContent[key] == value
    assert snapshot(database.parent) == before
