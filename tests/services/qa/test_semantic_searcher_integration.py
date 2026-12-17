"""Real SQLite, BM25 and in-memory Qdrant with fixed query embeddings."""

import logging
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import UUID

import pytest
from qdrant_client import QdrantClient, models

from app.config.qa import QAConfig
from app.services.qa.models import QAUnavailableError, QueryAnalysis
from app.services.qa.ranking import RankingService
from app.services.qa.semantic_searcher import SemanticSearcher
from app.services.repository.access_service import RepositoryAccessService
from app.services.repository.bootstrap import create_retrieval_service
from app.services.repository.browse_models import BrowseQuery
from app.services.repository.browse_service import BrowseService
from app.services.repository.config import RepositoryConfig
from app.services.repository.initializer import RepositoryInitializer
from app.storage.knowledge.browse_store import SQLiteBrowseStore
from app.storage.search.bm25_index import BM25Document
from app.storage.vector.base import VectorPoint
from tests.fakes.analysis import make_analysis, make_knowledge

NOW = datetime(2026, 12, 8, tzinfo=UTC)
CUTOFF = NOW - timedelta(days=7)


@pytest.fixture
def stack(tmp_path, monkeypatch):
    config = RepositoryConfig(
        sqlite_path=tmp_path / "knowledge.db",
        bm25_index_path=tmp_path / "bm25.pkl",
        auto_create_collections=False,
    )
    client = QdrantClient(":memory:")
    client.create_collection(
        config.qdrant_collection,
        vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE),
    )
    monkeypatch.setattr("app.storage.vector.qdrant_store.QdrantClient", lambda **kw: client)
    initializer = RepositoryInitializer(config)
    embedding = Mock()
    embedding.embed_text.return_value = [1.0, 0.0]
    monkeypatch.setattr(initializer, "validate_config", lambda: [])
    monkeypatch.setattr(initializer, "_init_embedding_provider", lambda: embedding)
    try:
        initializer.initialize()
        store = initializer.sqlite_store
        vector = initializer.qdrant_store
        # Deleted and expired rows deliberately outrank the eligible boundary record.
        items = [
            make_knowledge(make_analysis(i, source=source, source_type=kind)).model_copy(
                update={"id": str(UUID(int=i + 1)), "published_at": stamp}
            )
            for i, (source, kind, stamp) in enumerate(
                [
                    ("deleted", "rss", NOW),
                    ("old", "github", CUTOFF - timedelta(microseconds=1)),
                    ("boundary", "rss", CUTOFF),
                ]
            )
        ]
        store.save_objects(items)
        initializer.bm25_index.build(
            [
                BM25Document(id=item.id, text="agents", content_hash=item.content_hash)
                for item in items
            ]
        )
        vector.upsert_points(
            [
                VectorPoint(item.id, [1.0, i / 10], vector.build_payload(item))
                for i, item in enumerate(items)
            ]
        )
        assert store.delete_by_id(items[0].id)
        access = RepositoryAccessService(store)
        policy = QAConfig(retrieve_multiplier=1)
        searcher = SemanticSearcher(
            create_retrieval_service(initializer),
            BrowseService(access, SQLiteBrowseStore(config.sqlite_path)),
            access,
            policy,
            RankingService(policy, clock=lambda: NOW),
            clock=lambda: NOW,
        )
        yield searcher, items, embedding, initializer.bm25_index
    finally:
        initializer.shutdown()


def question(query, *, recent=False):
    return QueryAnalysis(
        question=f"{query} last 7 days" if recent else query,
        normalized_query=query,
        time_range_days=7 if recent else None,
        analyzed_at=NOW,
    )


def test_vector_only_matches_exact_iso_publication_boundary(stack):
    searcher, items, _, _ = stack
    # No BM25 document contains this term. A numeric timestamp filter would lose this hit.
    result = searcher.search(
        question("semantic", recent=True), filters=BrowseQuery(published_before=CUTOFF), top_k=1
    )
    assert [row.knowledge_id for row in result] == [items[2].id]
    assert result[0].content_hash == items[2].content_hash
    assert result[0].retrieval_method == "hybrid"


def test_bm25_cannot_restore_old_or_deleted_rows_when_vector_fails(stack, caplog):
    searcher, items, embedding, _ = stack
    embedding.embed_text.side_effect = RuntimeError("sensitive provider details")
    with caplog.at_level(logging.INFO):
        result = searcher.search(question("agents", recent=True))
    assert [row.knowledge_id for row in result] == [items[2].id]
    assert "agents" not in caplog.text
    assert "sensitive provider details" not in caplog.text
    assert "Vector search failed" in caplog.text


def test_multi_source_restrictions_and_unfiltered_live_ids(stack):
    searcher, items, _, _ = stack
    results = searcher.search(question("agents"))
    assert {row.knowledge_id for row in results} == {items[1].id, items[2].id}
    filtered = searcher.search(
        question("agents"),
        filters=BrowseQuery(source_types=["rss", "huggingface"], topics=["AI"]),
        top_k=1,
    )
    assert [r.knowledge_id for r in filtered] == [items[2].id]


def test_only_deleted_source_does_not_trigger_embedding(stack):
    searcher, _, embedding, _ = stack
    assert searcher.search(question("agents"), filters=BrowseQuery(source_names=["deleted"])) == []
    embedding.embed_text.assert_not_called()


def test_both_branches_down_is_not_an_empty_success(stack, monkeypatch, caplog):
    searcher, _, embedding, bm25 = stack
    embedding.embed_text.side_effect = RuntimeError("private question")
    monkeypatch.setattr(bm25, "search", Mock(side_effect=RuntimeError("private question")))
    with pytest.raises(QAUnavailableError):
        searcher.search(question("private question"))
    assert "private question" not in caplog.text


def test_ranked_context_does_not_restore_deleted_or_expired_related_items(stack):
    searcher, items, _, _ = stack
    context_id = items[2].id
    rows = searcher.search_ranked(question("agents"), context_knowledge_id=context_id)
    assert [(r.rank, r.candidate.knowledge_id) for r in rows] == [(1, context_id), (2, items[1].id)]
    assert rows[0].candidate.retrieval_method == "context"
    recent = searcher.search_ranked(
        question("agents", recent=True), context_knowledge_id=context_id
    )
    assert [r.candidate.knowledge_id for r in recent] == [context_id]
