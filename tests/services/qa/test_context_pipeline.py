"""Connect ranking, selection, SQLite assembly and validation without an LLM."""

import subprocess
import sys
from dataclasses import replace
from hashlib import sha256
from typing import get_args

import pytest

from app.config.qa import QAConfig
from app.services.qa import (
    Candidate,
    ContextAssembler,
    ContextBlock,
    ContextPack,
    ContextSelector,
    ContextValidationError,
    ContextValidator,
    QueryAnalysis,
    RankingService,
)
from app.services.qa.context_validator import ContextValidationCode
from app.services.repository.access_service import RepositoryAccessService
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore
from tests.fakes.analysis import NOW, make_analysis, make_knowledge


@pytest.fixture
def live_pipeline(tmp_path):
    store = SQLiteKnowledgeStore(tmp_path / "evidence.db")
    try:
        items = [make_knowledge(make_analysis(index)) for index in (1, 2)]
        store.save_objects(items)
        hits = [
            Candidate(
                knowledge_id=item.id,
                title=item.title,
                source_url=item.source_url,
                source_name=item.source_name,
                source_type=item.source_type,
                published_at=NOW,
                snippet="Deliberately incomplete preview",
                base_score=1.0,
                retrieval_method="hybrid",
                content_hash=item.content_hash,
            )
            for item in items
        ]
        config = QAConfig()
        analysis = QueryAnalysis(question="AI?", normalized_query="AI", analyzed_at=NOW)
        ranked = RankingService(config, clock=lambda: NOW).rank(hits, analysis, top_k=2)
        selected = ContextSelector(config).select(ranked)
        assert [r.candidate.knowledge_id for r in selected] == [item.id for item in items]
        assembler = ContextAssembler(RepositoryAccessService(store), config)
        yield store, items, selected, assembler, ContextValidator(config)
    finally:
        store.close()


def test_live_records_are_rechecked_after_selection(live_pipeline):
    store, items, selected, assembler, validator = live_pipeline
    initial = assembler.assemble(selected, question="AI?")
    assert isinstance(initial, ContextPack)
    assert validator.validate_or_empty(initial) is initial
    assert [b.label for b in initial.blocks] == ["K1", "K2"]
    assert store.delete_by_id(items[0].id)
    assert store.get_by_id(items[0].id, include_deleted=True) is not None

    pack = assembler.assemble(selected, question="AI?")
    validator.validate(pack)
    assert len(pack.blocks) == 1
    block = pack.blocks[0]
    assert isinstance(block, ContextBlock)
    assert (block.label, block.knowledge_id) == ("K1", items[1].id)
    assert block.text == items[1].content_text
    assert block.source_url == items[1].source_url
    assert pack.total_chars == len(block.text)
    assert pack.context_hash == sha256(f"{items[1].id}:{block.text}".encode()).hexdigest()
    assert pack.context_hash != initial.context_hash
    assert (pack.requested_items, pack.dropped_items) == (2, 1)
    assert store.delete_by_id(items[1].id)
    empty = assembler.assemble(selected, question="AI?")
    assert empty.is_empty() and empty.dropped_items == 2
    assert validator.validate_or_empty(empty) is empty


def test_broken_labels_do_not_silently_become_empty_context(live_pipeline):
    _, _, selected, assembler, validator = live_pipeline
    pack = assembler.assemble(selected, question="AI?")
    first, second = pack.blocks
    broken = replace(pack, blocks=(first, replace(second, label="K3")))
    with pytest.raises(ContextValidationError, match="^Context invalid: labels$"):
        validator.validate_or_empty(broken)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org:bad",
        "https://example.org:65536",
        "https://example.org/\x7f",
        "https://example.org/\u00a0",
        "http://host\\path",
    ],
)
def test_invalid_citation_cannot_cross_the_context_boundary(live_pipeline, url):
    _, _, selected, assembler, validator = live_pipeline
    pack = assembler.assemble(selected[:1], question="AI?")
    invalid = replace(pack, blocks=(replace(pack.blocks[0], source_url=url),))
    with pytest.raises(ContextValidationError, match="^Context invalid: url$"):
        validator.validate_or_empty(invalid)


def test_stable_error_categories():
    assert set(get_args(ContextValidationCode)) == {
        "budget",
        "labels",
        "identity",
        "content",
        "url",
        "score",
    }


def test_public_import_does_not_connect_to_database_or_provider():
    # Use a fresh interpreter so earlier imports cannot mask startup effects.
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
def guard(event, args):
    if event in {"sqlite3.connect", "socket.connect"}:
        raise AssertionError(event)
sys.addaudithook(guard)
from app.services.qa import ContextAssembler, ContextBlock, ContextPack
from app.services.qa import ContextSelector, ContextValidator
""",
        ],
        check=True,
        timeout=30,
    )
