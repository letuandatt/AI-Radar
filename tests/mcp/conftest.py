import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore

ROOT = Path(__file__).resolve().parents[2]
NAMES = {"list_recent_items", "search_knowledge", "get_knowledge_item"}


@pytest.fixture
def database(tmp_path):
    db = tmp_path / "knowledge.db"
    SQLiteKnowledgeStore(db).close()
    return db


def snapshot(path):
    return {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in path.iterdir() if p.is_file()}


def process_env(db, **env):
    return {
        **{k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "WINDIR", "HOME")},
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": str(ROOT),
        "SQLITE_PATH": str(db),
        "MCP_ENABLED": "true",
        "MCP_ALLOWED_SOURCE_NAMES": '["news"]',
        **env,
    }


@asynccontextmanager
async def session_for(db, **env):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "scripts.mcp_server"],
        env=process_env(db, **env),
        cwd=db.parent,
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        yield session
