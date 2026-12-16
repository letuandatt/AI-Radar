"""Prefer the live source, falling back to retrieval metadata for ordinary hits."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from tests.services.qa.test_context_assembler import article, assembler_for
from tests.services.qa.test_context_selector import ranked_item

NOW = datetime(2026, 12, 16, tzinfo=UTC)


def hit_with_metadata(rank):
    row = ranked_item(rank)
    return replace(
        row,
        candidate=replace(
            row.candidate,
            source_url="http://example.org/original",
            published_at=NOW,
            snippet="Preview only",
        ),
    )


def test_live_metadata_wins_and_retrieval_fills_missing_fields():
    live = article(1, "Full content beyond the snippet.")
    live.published_at = NOW - timedelta(days=1)
    fallback = article(2)
    fallback.source_url = None
    assembler, _ = assembler_for(live, fallback)
    rows = [hit_with_metadata(1), hit_with_metadata(2)]
    pack = assembler.assemble(rows, question="Q")
    first, second = pack.blocks
    assert (first.source_url, first.published_at) == (live.source_url, live.published_at)
    assert (second.source_url, second.published_at) == (rows[1].candidate.source_url, NOW)
    assert first.text == live.content_text
    assert all(b.source_url.startswith(("http://", "https://")) for b in pack.blocks)


def test_pin_requires_a_live_source_even_if_retrieval_has_a_stale_link():
    live = article(1)
    live.source_url = None
    assembler, _ = assembler_for(live)
    pack = assembler.assemble([hit_with_metadata(1)], question="Q", pinned_knowledge_id="id-1")
    assert pack.is_empty()
    assert pack.dropped_items == 1


def test_no_section_is_built_from_a_snippet_or_summary_alone():
    assembler, _ = assembler_for(article(1, " \t\r\n"))
    pack = assembler.assemble([hit_with_metadata(1)], question="Q")
    assert pack.is_empty()
    assert pack.dropped_items == 1
