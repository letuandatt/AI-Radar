"""Real SQLite, persisted BM25 and embedded Qdrant. No external calls."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from qdrant_client import QdrantClient

from app.config import settings
from app.core.utils import compute_text_hash
from app.models.knowledge_object import KnowledgeObject
from app.models.metadata import ExtractionResult
from app.pipelines.knowledge_update import run_knowledge_update
from app.services.repository import bootstrap, initializer
from app.services.repository.index_sync import BatchIndexSync
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore
from app.storage.search.bm25_index import BM25Index
from app.storage.vector import qdrant_store
from scripts import rebuild_embeddings


def article(external_id, content):
    return KnowledgeObject(
        source_type="rss",
        source_name="feed",
        external_id=external_id,
        source_url=f"https://example.org/{external_id}",
        content_hash=compute_text_hash(content),
        fetched_at=datetime.now(timezone.utc),
        title="News",
        content_text=content,
        metadata=ExtractionResult(
            summary="Example", topics=["AI"], entities=[], relevance_score=0.8
        ),
    )


@pytest.fixture
def repo(tmp_path, monkeypatch):
    client = QdrantClient(":memory:")
    monkeypatch.setattr(qdrant_store, "QdrantClient", lambda **kwargs: client)
    vectors = qdrant_store.QdrantVectorStore(url="http://localhost:6333")
    vectors.create_collection(dimensions=2)
    provider = MagicMock()
    provider.get_dimensions.return_value = 2
    provider.embed_batch.side_effect = lambda texts: [[0.2, 0.7] for _ in texts]
    repository = SimpleNamespace(
        sqlite_store=SQLiteKnowledgeStore(tmp_path / "news.db"),
        qdrant_store=vectors,
        bm25_index=BM25Index(tmp_path / "bm25.pkl"),
        embedding_provider=provider,
    )
    try:
        yield repository
    finally:
        repository.sqlite_store.close()
        vectors.close()


def test_upsert_uses_canonical_id_and_replays_only_changes(repo):
    sync = BatchIndexSync(repo)
    first, replacement = article("1", "yesterday"), article("1", "today")
    assert sync.save_objects([first]).created == 1
    assert sync.flush() == 1
    assert sync.save_objects([replacement]).updated == 1
    assert sync.flush() == 1
    assert sync.save_objects([replacement]).skipped == 1
    assert sync.flush() == 0
    assert repo.embedding_provider.embed_batch.call_count == 2
    assert repo.qdrant_store.count() == 1
    assert repo.qdrant_store.get_point(first.id).payload["content_hash"] == replacement.content_hash
    disk = BM25Index(repo.bm25_index.index_path)
    assert disk.load() == 1
    assert disk.search("today")[0].doc_id == first.id
    assert not disk.search("yesterday")


def test_failed_vector_retries_after_restart_without_new_input(repo, tmp_path):
    sync = BatchIndexSync(repo)
    obj = article("1", "recovery")
    sync.save_objects([obj])
    pipeline = SimpleNamespace(flush_indexes=sync.flush)
    empty = SimpleNamespace(articles=[])
    provider = repo.embedding_provider
    provider.embed_batch.side_effect = RuntimeError("offline")
    result = run_knowledge_update(empty, pipeline)
    assert result.index_sync_failed
    assert repo.bm25_index.search("recovery")
    repo.sqlite_store.close()
    repo.sqlite_store = SQLiteKnowledgeStore(tmp_path / "news.db")
    assert list(repo.sqlite_store.pending_index_updates()) == [obj.id]
    provider.embed_batch.side_effect = None
    provider.embed_batch.return_value = [[0.1, 0.3]]
    assert run_knowledge_update(empty, pipeline).objects_indexed == 1
    assert repo.qdrant_store.get_point(obj.id)
    assert run_knowledge_update(empty, pipeline) is None


def test_partial_batch_does_not_ack_remaining_or_superseding_tickets(repo, monkeypatch):
    sync = BatchIndexSync(repo)
    first, second = article("1", "first"), article("2", "second")
    sync.save_objects([first, second])
    monkeypatch.setattr(repo.qdrant_store, "upsert_points", MagicMock(side_effect=[1, 0]))
    with pytest.raises(RuntimeError, match="Incomplete"):
        sync.flush(batch_size=1)
    pending = repo.sqlite_store.pending_index_updates()
    assert list(pending) == [second.id]
    sync.save_objects([article("2", "changed")])
    repo.sqlite_store.acknowledge_index_updates(list(pending.values()))
    assert list(repo.sqlite_store.pending_index_updates()) == [second.id]


@pytest.mark.parametrize("vectors", [[], [[0.5]]])
def test_invalid_embedding_batch_never_writes_or_acknowledges(repo, vectors):
    sync = BatchIndexSync(repo)
    obj = article("1", "example")
    sync.save_objects([obj])
    repo.embedding_provider.embed_batch.side_effect = None
    repo.embedding_provider.embed_batch.return_value = vectors
    with pytest.raises(ValueError):
        sync.flush()
    assert repo.qdrant_store.count() == 0
    assert obj.id in repo.sqlite_store.pending_index_updates()


def test_queue_and_article_rollback_together(repo, monkeypatch):
    sync = BatchIndexSync(repo)

    def fail(*args):
        raise RuntimeError("cannot queue")

    monkeypatch.setattr(repo.sqlite_store, "_queue_index_update", fail)
    with pytest.raises(RuntimeError):
        sync.save_objects([article("1", "rollback")])
    assert repo.sqlite_store.count() == 0
    assert not repo.sqlite_store.pending_index_updates()


def test_bm25_write_failure_keeps_previous_file_and_pending_work(repo, monkeypatch, tmp_path):
    sync = BatchIndexSync(repo)
    sync.save_objects([article("1", "saved")])
    sync.flush()
    previous = repo.bm25_index.index_path.read_bytes()
    before = set(tmp_path.iterdir())
    sync.save_objects([article("2", "pending")])
    monkeypatch.setattr("app.storage.search.bm25_index.pickle.dump", MagicMock(side_effect=OSError))
    with pytest.raises(OSError):
        sync.flush()
    assert previous == repo.bm25_index.index_path.read_bytes()
    assert set(tmp_path.iterdir()) == before
    assert repo.sqlite_store.pending_index_updates()


def test_cli_requires_apply_ignores_deleted_and_preserves_other_vectors(
    repo, monkeypatch, tmp_path
):
    path = tmp_path / "news.db"
    config = SimpleNamespace(sqlite_path=path, embedding_provider="ollama")
    monkeypatch.setattr(settings, "get_settings", lambda: config)
    monkeypatch.setattr(bootstrap, "build_repository_config", lambda _: None)
    repo.initialize, repo.shutdown = MagicMock(), MagicMock()
    factory = MagicMock(return_value=repo)
    monkeypatch.setattr(initializer, "RepositoryInitializer", factory)
    assert rebuild_embeddings.main(["--apply"]) == 1
    prior, live, deleted = article("1", "prior"), article("2", "current"), article("3", "deleted")
    sync = BatchIndexSync(repo)
    sync.save_objects([prior])
    sync.flush()
    repo.sqlite_store.delete_by_id(prior.id)
    repo.sqlite_store.save_objects([live, deleted])
    repo.sqlite_store.delete_by_id(deleted.id)
    assert rebuild_embeddings.main([]) == 0
    factory.assert_not_called()
    assert repo.qdrant_store.get_point(live.id) is None
    assert rebuild_embeddings.main(["--apply", "--batch-size", "1"]) == 0
    repo.initialize.assert_called_once_with(skip_bm25_load=True)
    repo.shutdown.assert_called_once()
    assert repo.bm25_index.get_all_document_ids() == [live.id]
    assert repo.qdrant_store.get_point(live.id)
    assert repo.qdrant_store.get_point(prior.id)
    assert repo.qdrant_store.get_point(deleted.id) is None


def test_missing_sqlite_never_created(monkeypatch, tmp_path):
    path = tmp_path / "missing.db"
    monkeypatch.setattr(settings, "get_settings", lambda: SimpleNamespace(sqlite_path=path))
    assert rebuild_embeddings.main(["--apply"]) == 1
    assert not path.exists()
    with pytest.raises(SystemExit):
        rebuild_embeddings.main(["--batch-size", "0"])
