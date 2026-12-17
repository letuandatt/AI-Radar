"""Real integrations for source management and local QA.

The Sprint 08 source workflow uses real external sources. The separate QA test
uses local Ollama, SQLite and BM25 with an empty vector search stub.

**Workflow Tested:**
1. Pre-flight Validation: Check real RSS, GitHub, HuggingFace sources
2. Source Configuration: Register sources via SourceConfigService
3. Status Management: Mark inactive → mark active (with re-validation)
4. Persistence: Verify data/source_status.json is created correctly

**Requirements:**
- Internet connection
- Valid API access (no tokens required for these public sources)

**Sources Used:**
- RSS: TechCrunch (https://techcrunch.com/feed/)
- GitHub: tiangolo/fastapi (public repo)
- HuggingFace: google-bert/bert-base-uncased (public model)
"""

import json
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest

from app.models.source import GitHubRepository, HFSource, HFSourceType, RSSSource
from app.services.source_config_service import SourceConfigService
from app.services.source_status_service import SourceStatusService
from app.services.source_validator import (
    GitHubValidator,
    HuggingFaceValidator,
    RSSValidator,
)
from app.storage.source_status import SourceStatusStorage

# ==============================================================================
# Test Data (Real Public Sources)
# ==============================================================================

REAL_RSS_SOURCE = {
    "name": "techcrunch_real",
    "url": "https://techcrunch.com/feed/",
}

REAL_GITHUB_SOURCE = {
    "name": "fastapi_real",
    "owner": "tiangolo",
    "repo": "fastapi",
}

REAL_HF_SOURCE = {
    "name": "bert_real",
    "resource_id": "google-bert/bert-base-uncased",
    "source_type": "model",
}

DATA_DIR = Path("data")
STATUS_FILE = DATA_DIR / "source_status.json"


# ==============================================================================
# Fixtures
# ==============================================================================


@pytest.fixture(autouse=True)
def isolated_workflow_directory(tmp_path, monkeypatch):
    """Keep workflow state in a fresh directory, including when QA is skipped."""
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def real_registries():
    """Create real (in-memory) registries for integration testing."""
    from app.config.settings import Settings
    from app.fetchers.registry import (
        ConfigBasedGitHubRegistry,
        ConfigBasedHFRegistry,
        ConfigBasedSourceRegistry,
    )

    # Tạo một object Settings giả lập hợp lệ để thỏa mãn constructor của Registry
    dummy_settings = Settings(
        groq_api_key="test_key",
        cohere_api_key="test_key",
        qdrant_url="http://localhost:6333",
        qdrant_api_key="test_key",
        zalo_app_id="test",
        zalo_app_secret="test",
        zalo_access_token="test",
        zalo_webhook_secret="test",
        rss_sources=[],
        github_repositories=[],
        hf_sources=[],
    )

    rss_registry = ConfigBasedSourceRegistry(dummy_settings)
    github_registry = ConfigBasedGitHubRegistry(dummy_settings)
    hf_registry = ConfigBasedHFRegistry(dummy_settings)

    return rss_registry, github_registry, hf_registry


@pytest.fixture
def config_service(real_registries):
    """Provide a real SourceConfigService instance."""
    rss_reg, gh_reg, hf_reg = real_registries
    return SourceConfigService(rss_reg, gh_reg, hf_reg)


@pytest.fixture
def status_service(real_registries):
    """Provide a real SourceStatusService instance with real storage."""
    rss_reg, gh_reg, hf_reg = real_registries
    storage = SourceStatusStorage(file_path=STATUS_FILE)
    return SourceStatusService(storage, rss_reg, gh_reg, hf_reg)


# ==============================================================================
# Stage 1: Pre-flight Validation (T108 Real)
# ==============================================================================


@pytest.mark.integration
@pytest.mark.slow
class TestStage1_Validation:
    """Stage 1: Validate real sources using SourceValidator (T108)."""

    def test_validate_real_rss_source(self):
        """Verify that TechCrunch RSS feed is accessible and valid."""
        validator = RSSValidator(timeout=15.0)
        source = RSSSource(name=REAL_RSS_SOURCE["name"], url=REAL_RSS_SOURCE["url"])

        result = validator.validate(source)

        assert result.is_valid is True, f"RSS validation failed: {result.error_message}"
        assert result.details.get("url") == REAL_RSS_SOURCE["url"]
        print(f"\n✅ RSS Validated: {source.url}")

    @pytest.mark.xfail(
        reason="GitHub API rate limit (60 req/hr without token). Set GITHUB_TOKEN to fix.",
        raises=AssertionError,
    )
    def test_validate_real_github_source(self):
        """Verify that tiangolo/fastapi GitHub repo is accessible."""
        validator = GitHubValidator(timeout=15.0)
        source = GitHubRepository(
            name=REAL_GITHUB_SOURCE["name"],
            owner=REAL_GITHUB_SOURCE["owner"],
            repo=REAL_GITHUB_SOURCE["repo"],
        )

        result = validator.validate(source)

        assert result.is_valid is True, f"GitHub validation failed: {result.error_message}"
        print(f"\n✅ GitHub Validated: {source.owner}/{source.repo}")

    def test_validate_real_huggingface_source(self):
        """Verify that bert-base-uncased model is accessible on HuggingFace."""
        validator = HuggingFaceValidator(timeout=15.0)
        source = HFSource(
            name=REAL_HF_SOURCE["name"],
            resource_id=REAL_HF_SOURCE["resource_id"],
            source_type=HFSourceType.MODEL,
        )

        result = validator.validate(source)

        assert result.is_valid is True, f"HuggingFace validation failed: {result.error_message}"
        print(f"\n✅ HuggingFace Validated: {source.resource_id}")


# ==============================================================================
# Stage 2: Source Configuration (T104 Real)
# ==============================================================================


@pytest.mark.integration
@pytest.mark.slow
class TestStage2_Configuration:
    """Stage 2: Register real sources via SourceConfigService (T104)."""

    def test_update_real_rss_source(self, config_service, real_registries):
        """Register TechCrunch RSS and verify it appears in registry."""
        rss_reg, _, _ = real_registries

        result = config_service.update_source(
            source_type="rss",
            name=REAL_RSS_SOURCE["name"],
            config={"url": REAL_RSS_SOURCE["url"]},
        )

        assert result.is_valid is True, f"Config update failed: {result.error_message}"

        # Verify it's in the registry
        registered = rss_reg.get_by_name(REAL_RSS_SOURCE["name"])
        assert registered.url == REAL_RSS_SOURCE["url"]
        print(f"\n✅ RSS Registered: {registered.name}")

    @pytest.mark.xfail(
        reason="GitHub API rate limit (60 req/hr without token). Set GITHUB_TOKEN to fix.",
        raises=AssertionError,
    )
    def test_update_real_github_source(self, config_service, real_registries):
        """Register FastAPI GitHub repo and verify."""
        _, gh_reg, _ = real_registries

        result = config_service.update_source(
            source_type="github",
            name=REAL_GITHUB_SOURCE["name"],
            config={
                "owner": REAL_GITHUB_SOURCE["owner"],
                "repo": REAL_GITHUB_SOURCE["repo"],
            },
        )

        assert result.is_valid is True, f"Config update failed: {result.error_message}"

        registered = gh_reg.get_by_name(REAL_GITHUB_SOURCE["name"])
        assert registered.owner == "tiangolo"
        assert registered.repo == "fastapi"
        print(f"\n✅ GitHub Registered: {registered.name}")

    def test_update_real_huggingface_source(self, config_service, real_registries):
        """Register BERT HuggingFace model and verify."""
        _, _, hf_reg = real_registries

        result = config_service.update_source(
            source_type="huggingface",
            name=REAL_HF_SOURCE["name"],
            config={
                "resource_id": REAL_HF_SOURCE["resource_id"],
                "source_type": "model",
            },
        )

        assert result.is_valid is True, f"Config update failed: {result.error_message}"

        registered = hf_reg.get_by_name(REAL_HF_SOURCE["name"])
        assert registered.resource_id == REAL_HF_SOURCE["resource_id"]
        print(f"\n✅ HuggingFace Registered: {registered.name}")

    def test_get_source_schema(self, config_service):
        """Verify that JSON schema is correctly exposed (INFRA-002 prep)."""
        schema = config_service.get_source_schema("rss")

        assert schema is not None
        assert "properties" in schema
        assert "url" in schema["properties"]
        print(f"\n✅ JSON Schema Exposed for RSS: {list(schema['properties'].keys())}")


# ==============================================================================
# Stage 3: Status Management (T106 Real)
# ==============================================================================


@pytest.mark.integration
@pytest.mark.slow
class TestStage3_StatusManagement:
    """Stage 3: Manage source status via SourceStatusService (T106)."""

    def test_mark_inactive_real_source(self, status_service):
        """Mark a source as inactive and verify persistence."""
        status_service.mark_inactive(
            source_name="techcrunch_real",
            source_type="rss",
            error_message="Simulated network error for testing",
        )

        # Verify file was created
        assert STATUS_FILE.exists(), "source_status.json should be created"

        # Verify content
        status = status_service.get_status("techcrunch_real")
        assert status is not None
        assert status.is_active is False
        assert status.error_message == "Simulated network error for testing"
        assert status.last_checked is not None

        print(f"\n✅ Marked Inactive: {status.source_name} - {status.error_message}")

    def test_mark_active_with_revalidation(self, status_service, real_registries):
        """Mark source as active WITH re-validation (T106 hook).

        This test verifies the critical hook: when re-activating a source,
        the service MUST call SourceValidator to confirm it's still valid.
        """
        rss_reg, _, _ = real_registries

        # First, register the source in registry (required for re-validation)
        rss_reg.register(RSSSource(name=REAL_RSS_SOURCE["name"], url=REAL_RSS_SOURCE["url"]))

        # Mark as inactive first
        status_service.mark_inactive(
            source_name=REAL_RSS_SOURCE["name"],
            source_type="rss",
            error_message="Previous error",
        )

        # Now try to reactivate - should trigger real HTTP validation
        result = status_service.mark_active(
            source_name=REAL_RSS_SOURCE["name"],
            source_type="rss",
        )

        # Should succeed because TechCrunch RSS is really accessible
        assert result is True, "Re-activation should succeed for valid source"

        # Verify status is now active
        status = status_service.get_status(REAL_RSS_SOURCE["name"])
        assert status is not None
        assert status.is_active is True
        assert status.error_message is None

        print(f"\n✅ Re-activated with validation: {status.source_name}")

    def test_mark_active_fails_for_invalid_source(self, status_service, real_registries):
        """Verify that re-activation FAILS when source is no longer valid.

        This tests the defensive re-validation logic: even if admin tries to
        reactivate, the system must confirm source is still accessible.
        """
        rss_reg, _, _ = real_registries

        # Register a FAKE source that doesn't exist
        fake_source = RSSSource(
            name="fake_source",
            url="https://this-domain-definitely-does-not-exist-12345.com/feed",
        )
        rss_reg.register(fake_source)

        # Try to reactivate - should FAIL validation
        result = status_service.mark_active(
            source_name="fake_source",
            source_type="rss",
        )

        assert result is False, "Re-activation should fail for invalid source"

        # Verify status remains inactive with error message
        status = status_service.get_status("fake_source")
        assert status is not None
        assert status.is_active is False
        assert status.error_message is not None
        assert len(status.error_message) > 0

        print(f"\n✅ Re-activation correctly failed: {status.error_message}")


# ==============================================================================
# Stage 4: Atomic Write & Persistence Verification
# ==============================================================================


@pytest.mark.integration
@pytest.mark.slow
class TestStage4_Persistence:
    """Stage 4: Verify atomic write and file structure (T106)."""

    def test_atomic_write_creates_valid_json(self, status_service):
        """Verify that source_status.json is valid JSON after writes."""
        # Perform multiple writes
        status_service.mark_inactive("src1", "rss", "Error 1")
        status_service.mark_inactive("src2", "github", "Error 2")
        status_service.mark_inactive("src3", "huggingface", "Error 3")

        # Read file directly (not through storage)
        assert STATUS_FILE.exists()
        with open(STATUS_FILE, encoding="utf-8") as f:
            data = json.load(f)

        # Verify structure
        assert isinstance(data, dict)
        assert len(data) == 3
        assert "src1" in data
        assert "src2" in data
        assert "src3" in data

        # Verify each entry has required fields
        for name, status_data in data.items():
            assert "source_name" in status_data
            assert "source_type" in status_data
            assert "is_active" in status_data
            assert status_data["is_active"] is False

        print(f"\n✅ Atomic write verified: {len(data)} entries persisted")

    def test_no_temp_files_left_behind(self, status_service):
        """Verify that atomic write doesn't leave .tmp files behind."""
        status_service.mark_inactive("test_source", "rss", "Test error")

        # Check for any .tmp files in data directory
        if DATA_DIR.exists():
            tmp_files = list(DATA_DIR.glob("*.tmp"))
            assert len(tmp_files) == 0, f"Found leftover .tmp files: {tmp_files}"

        print("\n✅ No .tmp files left behind (atomic write clean)")

    def test_get_all_statuses(self, status_service):
        """Verify retrieval of all tracked statuses."""
        status_service.mark_inactive("src_a", "rss", "Error A")
        status_service.mark_inactive("src_b", "github", "Error B")

        all_statuses = status_service.get_all_statuses()

        assert len(all_statuses) == 2
        names = {s.source_name for s in all_statuses}
        assert "src_a" in names
        assert "src_b" in names

        print(f"\n✅ Retrieved {len(all_statuses)} statuses from storage")


# ==============================================================================
# Stage 5: Full End-to-End Workflow
# ==============================================================================


@pytest.mark.integration
@pytest.mark.slow
class TestStage5_EndToEnd:
    """Stage 5: Execute the full workflow from validation → config → status."""

    def test_full_workflow_new_source(self, config_service, status_service, real_registries):
        """Complete workflow: validate → register → simulate failure → reactivate.

        This is the MASTER test that exercises the full Sprint 08 pipeline.
        """
        print("\n" + "=" * 70)
        print("🎬 FULL END-TO-END WORKFLOW")
        print("=" * 70)

        rss_reg, _, _ = real_registries
        source_name = "e2e_test_rss"
        source_url = REAL_RSS_SOURCE["url"]

        # Step 1: Pre-flight validation
        print("\n[Step 1] Pre-flight validation...")
        validator = RSSValidator(timeout=15.0)
        validation_result = validator.validate(RSSSource(name=source_name, url=source_url))
        assert validation_result.is_valid is True
        print(f"  ✓ Source validated: {source_url}")

        # Step 2: Register via Config Service
        print("\n[Step 2] Register via SourceConfigService...")
        config_result = config_service.update_source(
            source_type="rss",
            name=source_name,
            config={"url": source_url},
        )
        assert config_result.is_valid is True
        print("  ✓ Source registered in registry")

        # Step 3: Simulate runtime failure
        print("\n[Step 3] Simulate runtime failure...")
        status_service.mark_inactive(
            source_name=source_name,
            source_type="rss",
            error_message="Connection timeout (simulated)",
        )

        status = status_service.get_status(source_name)
        assert status.is_active is False
        print(f"  ✓ Source marked inactive: {status.error_message}")

        # Step 4: Admin tries to reactivate
        print("\n[Step 4] Admin attempts re-activation...")
        reactivation_result = status_service.mark_active(
            source_name=source_name,
            source_type="rss",
        )
        assert reactivation_result is True
        print("  ✓ Re-activation successful (source still valid)")

        # Step 5: Verify final state
        print("\n[Step 5] Verify final state...")
        final_status = status_service.get_status(source_name)
        assert final_status.is_active is True
        assert final_status.error_message is None
        print("  ✓ Source is active and healthy")

        # Step 6: Verify file persistence
        print("\n[Step 6] Verify file persistence...")
        assert STATUS_FILE.exists()
        with open(STATUS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        assert source_name in data
        assert data[source_name]["is_active"] is True
        print(f"  ✓ State persisted to {STATUS_FILE}")

        print("\n" + "=" * 70)
        print("🎉 END-TO-END WORKFLOW COMPLETED SUCCESSFULLY")
        print("=" * 70)


# ==============================================================================
# Execution
# ==============================================================================


@pytest.mark.integration
def test_qa_with_local_ollama(tmp_path):
    """Use a real local chain and SQLite/BM25 seed without a separate embedding server."""
    from app.config.settings import Settings
    from app.integrations.ollama.ollama_client import OLLAMA_BASE_URL
    from app.prompts.loader import PromptLoader
    from app.services.qa import (
        AnswerValidator,
        ContextAssembler,
        ContextSelector,
        ContextValidator,
        QueryAnalyzer,
        RankingService,
        SemanticSearcher,
    )
    from app.services.qa.answer_generator import AnswerGenerator
    from app.services.qa.formatter import AnswerFormatter
    from app.services.qa.qa_prompt import QAPromptFactory
    from app.services.qa.rag_executor import RAGExecutor
    from app.services.repository.access_service import RepositoryAccessService
    from app.services.repository.bootstrap import create_llm_chain
    from app.services.repository.browse_service import BrowseService
    from app.services.retrieval.fusion_retriever import FusionRetriever
    from app.services.retrieval.retrieval_service import RetrievalService
    from app.services.retrieval.vector_search import VectorSearchService
    from app.storage.knowledge.browse_store import SQLiteBrowseStore
    from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore
    from app.storage.search.bm25_index import BM25Document, BM25Index
    from tests.fakes.analysis import make_analysis, make_knowledge

    settings = Settings(
        groq_api_key="",
        cohere_api_key="",
        qdrant_url="http://localhost:6333",
        qdrant_api_key="",
        llm_primary_provider="ollama",
        llm_fallback_providers=[],
    )
    try:
        response = httpx.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=2, trust_env=False)
        response.raise_for_status()
    except httpx.HTTPError:
        pytest.skip("Local Ollama server is unavailable")
    if settings.ollama_model not in {model["name"] for model in response.json()["models"]}:
        pytest.skip("Configured local Ollama model is not installed")

    chain = create_llm_chain(settings)
    config = settings.qa
    loader = PromptLoader()
    question = "What is the launch code for Project Lumen?"
    item = make_knowledge(make_analysis(1)).model_copy(
        update={
            "title": "Project Lumen launch code",
            "content_text": f"{question} The official launch code for Project Lumen is ORBIT-7319.",
            "source_url": "https://example.org/lumen",
        }
    )

    db = tmp_path / "knowledge.db"
    with closing(SQLiteKnowledgeStore(db)) as store:
        store.save_objects([item])
        access = RepositoryAccessService(store)
        index = BM25Index()
        index.build(
            [BM25Document(id=item.id, text=item.content_text, content_hash=item.content_hash)]
        )
        vector = Mock(spec=VectorSearchService)
        vector.search.return_value = []
        retrieval = RetrievalService(vector, FusionRetriever(vector, index), index, store)
        searcher = SemanticSearcher(
            retrieval,
            BrowseService(access, SQLiteBrowseStore(db)),
            access,
            config,
            RankingService(config),
        )
        executor = RAGExecutor(
            QueryAnalyzer(chain, loader, config),
            searcher,
            ContextSelector(config),
            ContextAssembler(access, config),
            ContextValidator(config),
            QAPromptFactory(loader, config),
            AnswerGenerator(chain, config),
            AnswerValidator(config),
            config,
        )
        result = executor.execute(question, top_k=1)
        assert result.answered
        (source,) = result.pack.blocks
        assert source.knowledge_id == item.id
        assert result.draft.citation_ids == [source.label]
        assert "ORBIT-7319" in result.draft.answer
        assert "[K1]" in result.draft.answer.upper()

        formatted = AnswerFormatter(config).format(result)
        assert formatted.status == "answered"
        assert "ORBIT-7319" in formatted.answer and "[K1]" in formatted.answer
        (citation,) = formatted.citations
        assert citation.label == "K1" and citation.knowledge_id == item.id
        assert citation.source_url == item.source_url


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s", "-m", "integration"])
