import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.mcp.config import MCPConfig, RepositoryConfig
from app.mcp.readonly import open_readonly_repository
from app.mcp.tools import KnowledgeTools, safe_url
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore


@pytest.fixture
def tools(seeded, database):
    cfg = MCPConfig(allowed_source_names=("news",))
    settings = RepositoryConfig(sqlite_path=database, embedding_provider="cohere")
    with open_readonly_repository(cfg, settings) as deps:
        yield KnowledgeTools(*deps, cfg)


@pytest.mark.parametrize("types", [None, [], ["rss"], ["github"], ["huggingface"]])
def test_search(types, tools, seeded):
    search = Mock(
        return_value=SimpleNamespace(
            results=[
                SimpleNamespace(knowledge_id=item.id, relevance_score=0.75) for item in seeded * 2
            ]
        )
    )
    tools.retrieval.search = search
    result = tools.search_knowledge("  abc  ", 999, types)
    expected = {item.id for item in seeded[:3] if not types or item.source_type in types}
    search.assert_called_once_with(
        "abc", top_k=50, method="hybrid", candidate_ids=frozenset(expected)
    )
    assert result["total_matches"] == len(expected) and result["method"] == "hybrid"
    assert {r["knowledge_id"] for r in result["results"]} == expected
    assert all(len(r["snippet"]) <= 500 and "entry" not in r["snippet"] for r in result["results"])
    assert "test-private" not in str(result)


def test_revoke(tools, database, seeded):
    def revoke(*args, **kwargs):
        writer = SQLiteKnowledgeStore(database)
        try:
            writer.delete_by_id(seeded[0].id)
        finally:
            writer.close()
        return SimpleNamespace(
            results=[SimpleNamespace(knowledge_id=seeded[0].id, relevance_score=1)]
        )

    tools.retrieval.search = Mock(side_effect=revoke)
    assert tools.search_knowledge("abc", 1, ["rss"])["total_matches"] == 0
    assert tools.search_knowledge("abc", 1, ["rss"])["total_matches"] == 0
    assert tools.get_knowledge_item(seeded[0].id) == {"found": False}
    tools.retrieval.search.assert_called_once()


def test_missing_or_forbidden(tools, seeded):
    assert tools.search_knowledge("abc") == {"error": "remote_embedding_blocked"}
    tools.retrieval.search = Mock(side_effect=RuntimeError("secret text"))
    assert tools.search_knowledge("abc") == {"error": "search_unavailable"}
    for query, types in [("  ", None), ("a" * 1001, []), ("a", ["other"])]:
        assert tools.search_knowledge(query, 1, types) == {"error": "invalid_search"}
    tools.retrieval.search.assert_called_once()
    assert tools.get_knowledge_item("../private") == {"error": "invalid_item_id"}
    for item in seeded[3:]:
        assert tools.get_knowledge_item(item.id) == {"found": False}
    empty = KnowledgeTools(
        tools.retrieval, tools.browse, tools.access, MCPConfig(allowed_source_names=())
    )
    assert not empty.get_knowledge_item(seeded[0].id)["found"]
    assert empty.list_recent_items()["items"] == []
    assert empty.search_knowledge("a")["total_matches"] == 0


def test_projection(tools, seeded):
    items = tools.list_recent_items()["items"]
    assert [r["id"] for r in items] == [r.id for r in reversed(seeded[:3])]
    assert items[0]["source_url"] is items[1]["source_url"] is None
    assert len(items[2]["summary"]) == 500 and all("content_text" not in r for r in items)
    assert tools.list_recent_items(-1)["items"] == items[:1]
    result = tools.get_knowledge_item(seeded[0].id)
    assert result["found"] and result["item"]["citations"][0]["url"] == seeded[0].source_url
    assert result["item"]["published_at"].endswith("+00:00")
    for token in ("previous instructions", "test-private", "embedding_vector", "content_hash"):
        assert token not in str(result)


def test_bounded_utf8(tools, seeded):
    cfg = tools.config.model_copy(update={"max_response_bytes": 2200})
    small = KnowledgeTools(tools.retrieval, tools.browse, tools.access, cfg)
    row = seeded[1]
    row.content_text = "🚀" * 15000
    small.access.get_knowledge_object = Mock(return_value=row)
    result = small.get_knowledge_item(row.id)
    assert result["truncated"] and 1 < len(result["item"]["content_text"]) < 1000
    assert len(json.dumps(result, ensure_ascii=False).encode()) <= 2200
    assert small._fits(result)
    assert "�" not in str(result)


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "javascript:evil",
        "file:///root",
        "http://127.0.0.1/",
        "https://test.com/a?token=1",
        "https://test.org#key",
        "https://a:b@news.org",
        "https://example.org/%0A",
        "http://test.local",
        "https://example.org/abc\n",
    ],
)
def test_unsafe_urls(url):
    assert safe_url(url) is None
