"""Publish committed batch writes to the shared keyword and vector indexes."""

from typing import TYPE_CHECKING

from app.models.knowledge_object import KnowledgeObject
from app.services.vector.sync_service import VectorSyncService
from app.storage.knowledge.knowledge_store import SaveResult
from app.storage.search.bm25_index import BM25Document

if TYPE_CHECKING:
    from app.services.repository.initializer import RepositoryInitializer


class BatchIndexSync:
    """SQLite is authoritative. Never hold a write transaction while embedding."""

    def __init__(self, repository: "RepositoryInitializer") -> None:
        self.repository = repository

    def save_objects(self, objects: list[KnowledgeObject]) -> SaveResult:
        return self.repository.sqlite_store.save_objects(objects, queue_indexes=True)

    def flush(self, *, rebuild: bool = False, batch_size: int = 32) -> int:
        """Refresh BM25 once per run and upsert pending live IDs in bounded batches.

        A partial failure leaves the unfinished tickets for replay. A full repair
        also covers pre-queue data and never clears the existing collection.
        """
        if not 1 <= batch_size <= 96:
            raise ValueError("Expected a batch size between 1 and 96")
        store = self.repository.sqlite_store
        pending = store.pending_index_updates()
        if not pending and not rebuild:
            return 0

        # BM25 corpus statistics and content-hash deduplication are global.
        live = {obj.id: obj for obj in store.get_all()}
        if rebuild and not live:
            raise ValueError("Refusing to rebuild from an empty repository")
        index = self.repository.bm25_index
        index.build([BM25Document.from_object(obj) for obj in live.values()])
        index.save()

        # A soft-deleted row must not be sent to the embedding provider.
        obsolete = [ticket for key, ticket in pending.items() if key not in live]
        if obsolete:
            store.acknowledge_index_updates(obsolete)
        ids = list(live) if rebuild else [key for key in pending if key in live]
        vectors = VectorSyncService(self.repository.qdrant_store)
        indexed = 0
        for start in range(0, len(ids), batch_size):
            keys = ids[start : start + batch_size]
            indexed += vectors.upsert_batch(
                [live[key] for key in keys], self.repository.embedding_provider
            )
            tickets = [pending[key] for key in keys if key in pending]
            if tickets:
                store.acknowledge_index_updates(tickets)
        return indexed
