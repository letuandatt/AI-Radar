import sqlite3
from contextlib import closing
from unittest.mock import Mock

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.mcp.config import MCPConfig, RepositoryConfig
from app.mcp.readonly import open_readonly_repository
from app.mcp.server import authenticated_http, create_mcp_server
from tests.mcp.conftest import NAMES, snapshot


async def test_http_each_request(database, monkeypatch):
    cfg = MCPConfig(
        enabled=True,
        transport="streamable-http",
        auth_token="key",
        allowed_origins=("http://localhost:8080",),
        allowed_source_names=("news",),
    )
    url = "http://127.0.0.1:8765/mcp"
    before = snapshot(database.parent)
    statements = []
    connect = sqlite3.connect

    def traced(path, *args, **kwargs):
        assert "mode=ro" in path and kwargs["uri"]
        db = connect(path, *args, **kwargs)
        db.set_trace_callback(statements.append)
        return db

    monkeypatch.setattr(sqlite3, "connect", traced)
    for target in [
        "app.storage.search.bm25_index.BM25Index.save",
        "app.storage.search.bm25_index.BM25Index.build",
        "app.storage.vector.qdrant_store.QdrantVectorStore.__init__",
        "app.storage.knowledge.sqlite_store.SQLiteKnowledgeStore._init_schema",
    ]:
        monkeypatch.setattr(target, Mock(side_effect=AssertionError(target)))
    with open_readonly_repository(cfg, RepositoryConfig(sqlite_path=database)) as deps:
        server = create_mcp_server(*deps, cfg)
        transport = httpx.ASGITransport(app=authenticated_http(server, cfg))
        async with (
            server.session_manager.run(),
            httpx.AsyncClient(
                transport=transport,
                headers={"Authorization": "Bearer key", "Origin": "http://localhost:8080"},
            ) as http,
        ):
            async with (
                streamable_http_client(url, http_client=http) as (read, write, _),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                assert {t.name for t in (await session.list_tools()).tools} == NAMES
                assert (await session.call_tool("list_recent_items", {})).structuredContent[
                    "items"
                ] == []
                before_wrong = len(statements)
                body = {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {"name": "list_recent_items", "arguments": {}},
                }
                for headers, status in [
                    ({"Authorization": "Bearer expired"}, 401),
                    ({"Host": "localhost:8765"}, 403),
                    ({"Origin": "null"}, 403),
                    ({"Origin": "https://evil.test"}, 403),
                    ({"Host": "127.0.0.1:1"}, 403),
                ]:
                    assert (await http.post(url, json=body, headers=headers)).status_code == status
                del http.headers["authorization"]
                for method in ["POST", "GET", "DELETE", "OPTIONS"]:
                    r = await http.request(method, url + "?token=key", json=body)
                    assert r.status_code == 401
                assert len(statements) == before_wrong
        with closing(deps[0].store.reader._connect()) as db:
            assert db.execute("PRAGMA query_only").fetchone() == (1,)
    assert statements and all(
        s.lstrip().upper().startswith(("PRAGMA", "SELECT", "BEGIN", "ROLLBACK")) for s in statements
    )
    assert snapshot(database.parent) == before
