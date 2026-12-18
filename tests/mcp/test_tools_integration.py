from uuid import uuid4

from mcp.shared.memory import create_connected_server_and_client_session

from app.mcp.config import MCPConfig
from app.mcp.readonly import open_readonly_repository
from app.mcp.server import create_mcp_server
from tests.mcp.conftest import session_for, snapshot


async def test_seeded_stdio(database, seeded):
    before = snapshot(database.parent)
    async with session_for(database, EMBEDDING_PROVIDER="cohere") as session:
        listing = await session.call_tool("list_recent_items", {})
        assert [item["id"] for item in listing.structuredContent["items"]] == [
            row.id for row in reversed(seeded[:3])
        ]
        for item_id in [seeded[3].id, seeded[4].id, str(uuid4())]:
            r = await session.call_tool("get_knowledge_item", {"item_id": item_id})
            assert r.structuredContent == {"found": False}
        detail = await session.call_tool("get_knowledge_item", {"item_id": seeded[1].id})
        assert detail.structuredContent["item"]["source_url"] is None
        assert "test-private" not in detail.model_dump_json()
        blocked = await session.call_tool("search_knowledge", {"query": "title"})
        assert blocked.structuredContent == {"error": "remote_embedding_blocked"}
        bad = await session.call_tool(
            "search_knowledge", {"query": "private", "source_types": ["bad"]}
        )
        assert bad.isError and "private" not in bad.model_dump_json()
    assert before == snapshot(database.parent)


async def test_sdk_hybrid(hybrid):
    cfg = MCPConfig(enabled=True, allowed_source_names=("news",))
    with open_readonly_repository(cfg, hybrid.settings) as deps:
        server = create_mcp_server(*deps, cfg)
        async with create_connected_server_and_client_session(server._mcp_server) as session:
            result = await session.call_tool(
                "search_knowledge", {"query": "entry", "source_types": ["github"]}
            )
            assert not result.isError
            out = result.structuredContent
            assert out["total_matches"] == 1 and out["results"][0]["knowledge_id"] == hybrid.item.id
            assert "test-private" not in result.model_dump_json()
            assert len(result.model_dump_json(exclude_none=True).encode()) <= cfg.max_response_bytes
