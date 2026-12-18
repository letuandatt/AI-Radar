import sqlite3
from contextlib import closing

import pytest

from app.mcp.config import MCPConfig
from app.mcp.readonly import open_readonly_repository
from app.mcp.tools import KnowledgeTools


@pytest.mark.parametrize("fault", ["embedding", "qdrant", "missing"])
def test_search_failure_cleanup(hybrid, fault):
    settings = hybrid.settings
    if fault == "embedding":
        hybrid.embedding.side_effect = ValueError("private")
    elif fault == "qdrant":
        hybrid.fake.query_points.side_effect = RuntimeError("private")
    else:
        settings = settings.model_copy(
            update={"bm25_index_path": settings.sqlite_path.with_suffix(".absent")}
        )
    cfg = MCPConfig(allowed_source_names=("news",))
    with open_readonly_repository(cfg, settings) as deps:
        tools = KnowledgeTools(*deps, cfg)
        assert tools.search_knowledge("entry") == {"error": "search_unavailable"}
        assert len(tools.list_recent_items()["items"]) == 3
        assert tools.get_knowledge_item(hybrid.item.id)["found"]
        with closing(deps[0].store.reader._connect()) as db:
            for sql in ("DELETE FROM knowledge_objects", "CREATE TABLE dummy (id INTEGER)"):
                with pytest.raises(sqlite3.OperationalError, match="readonly"):
                    db.execute(sql)
    if fault == "missing":
        hybrid.embedding.assert_not_called()
        hybrid.fake.close.assert_not_called()
    else:
        hybrid.fake.close.assert_called_once()
    if fault == "qdrant":
        hybrid.fake.query_points.assert_called_once()
