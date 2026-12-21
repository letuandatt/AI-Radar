"""Read existing artifacts only. No regular bootstrap, migrations, logging DB or index repair."""

import sqlite3
from collections.abc import Iterator
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from typing import Protocol

import httpx

from app.models.knowledge_object import KnowledgeObject
from app.services.repository.access_service import RepositoryAccessService
from app.services.repository.browse_service import BrowseService
from app.services.retrieval.fusion_retriever import FusionRetriever
from app.services.retrieval.retrieval_models import RetrievalResponse
from app.services.retrieval.retrieval_service import RetrievalService
from app.services.retrieval.vector_search import VectorSearchService
from app.storage.knowledge.browse_store import SQLiteBrowseStore
from app.storage.knowledge.sqlite_store import _SELECT_COLUMNS, SQLiteKnowledgeStore
from app.storage.search.bm25_index import BM25Index
from app.storage.vector.qdrant_store import QdrantVectorStore

from .config import MCPConfig, RepositoryConfig, local_origin


class Search(Protocol):
    def search(
        self, query: str, *, top_k: int, method: str, candidate_ids: frozenset[str]
    ) -> RetrievalResponse: ...


class RepositoryUnavailable(RuntimeError):
    def __init__(self) -> None:
        super().__init__("repository_unavailable")


class EmbeddingBlocked(RuntimeError):
    pass


class ReadBrowse(SQLiteBrowseStore):
    def __init__(self, path: Path):
        super().__init__(path)
        self.path = path.resolve()

    def _connect(self) -> sqlite3.Connection:
        # A closed WAL database can create sidecars even in mode=ro. For a clean snapshot
        # open a fresh immutable handle per read. Never ignore an active journal.
        wal = Path(str(self.path) + "-wal")
        if Path(str(self.path) + "-journal").exists() or (
            wal.exists() and not Path(str(self.path) + "-shm").exists()
        ):
            raise RepositoryUnavailable()
        uri = self._uri if wal.exists() else self._uri + "&immutable=1"
        db = sqlite3.connect(uri, uri=True, timeout=3)
        try:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            return db
        except BaseException:
            db.close()
            raise


class ReadStore(SQLiteKnowledgeStore):
    def __init__(self, reader: ReadBrowse):
        self.reader = reader
        with closing(reader._connect()) as db:
            db.execute(f"SELECT {_SELECT_COLUMNS},deleted_at FROM knowledge_objects LIMIT 0")

    def get_by_id(self, obj_id: str, include_deleted: bool = False) -> KnowledgeObject | None:
        with closing(self.reader._connect()) as db:
            row = db.execute(
                f"SELECT {_SELECT_COLUMNS} FROM knowledge_objects WHERE id=?"
                " AND deleted_at IS NULL",
                (obj_id,),
            ).fetchone()
        return self._row_to_knowledge_object(row) if row else None


class QueryEmbedding:
    """Query-only access to existing models. No implicit proxies, redirects or cloud fallback."""

    def __init__(self, settings: RepositoryConfig, client: httpx.Client):
        self.settings = settings
        self.client = client

    def embed_text(self, text: str) -> list[float]:
        if self.settings.embedding_provider == "ollama":
            url = self.settings.ollama_base_url.replace("://localhost:", "://127.0.0.1:")
            response = self.client.post(
                url + "/api/embed", json={"model": self.get_model_name(), "input": text}
            )
        else:
            key = self.settings.cohere_api_key.get_secret_value()
            if not key:
                raise RepositoryUnavailable()
            response = self.client.post(
                "https://api.cohere.com/v1/embed",
                headers={"Authorization": "Bearer " + key},
                json={
                    "model": self.get_model_name(),
                    "texts": [text],
                    "input_type": "search_query",
                },
            )
        response.raise_for_status()
        values = response.json()["embeddings"][0]
        if not isinstance(values, list) or len(values) != self.get_dimensions():
            raise RepositoryUnavailable()
        return [float(v) for v in values]

    def get_model_name(self) -> str:
        return (
            "nomic-embed-text-v2-moe"
            if self.settings.embedding_provider == "ollama"
            else "embed-multilingual-v3.0"
        )

    def get_dimensions(self) -> int:
        return 768 if self.settings.embedding_provider == "ollama" else 1024

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError


class ReadSearch:
    def __init__(self, store: ReadStore, settings: RepositoryConfig, config: MCPConfig):
        self.store = store
        self.settings = settings
        self.config = config

    def search(
        self, query: str, *, top_k: int, method: str, candidate_ids: frozenset[str]
    ) -> RetrievalResponse:
        s = self.settings
        if not candidate_ids or method != "hybrid":
            raise RepositoryUnavailable()
        if s.embedding_provider == "cohere":
            if not self.config.allow_remote_embedding:
                raise EmbeddingBlocked()
        elif s.embedding_provider == "ollama":
            try:
                local = local_origin(s.ollama_base_url)
            except ValueError:
                local = False
            if not local:
                raise EmbeddingBlocked()
        else:
            raise RepositoryUnavailable()
        if not local_origin(s.qdrant_url):
            raise RepositoryUnavailable()
        index = BM25Index(s.bm25_index_path)
        if not index.load():
            raise RepositoryUnavailable()
        with ExitStack() as stack:
            qdrant = QdrantVectorStore(
                url=s.qdrant_url,
                api_key=s.qdrant_read_key.get_secret_value(),
                ca_cert=s.qdrant_ca_cert,
            )
            stack.callback(qdrant.close)
            client = stack.enter_context(
                httpx.Client(trust_env=False, follow_redirects=False, timeout=15)
            )
            vector = VectorSearchService(qdrant, QueryEmbedding(s, client))
            fusion = FusionRetriever(vector, index, require_both=True)
            return RetrievalService(vector, fusion, index, self.store).search(
                query, top_k=top_k, method=method, candidate_ids=candidate_ids
            )


@contextmanager
def open_readonly_repository(
    config: MCPConfig, settings: RepositoryConfig | None = None
) -> Iterator[tuple[Search, BrowseService, RepositoryAccessService]]:
    try:
        cfg = settings or RepositoryConfig()
        reader = ReadBrowse(cfg.sqlite_path)
        store = ReadStore(reader)
        access = RepositoryAccessService(store)
    except Exception:
        raise RepositoryUnavailable() from None
    # SQLite handles belong to individual reads. Hybrid handles belong to one search.
    yield ReadSearch(store, cfg, config), BrowseService(access, reader), access
