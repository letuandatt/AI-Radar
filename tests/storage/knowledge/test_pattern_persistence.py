"""Real SQLite first-observation queries, atomic daily history and throughput."""

import sqlite3
from datetime import datetime, timedelta, timezone
from time import perf_counter
from unittest.mock import MagicMock

import pytest

from app.prompts.loader import PromptLoader
from app.services.analysis.models import DiscoveredPattern, PatternDescriptions, PatternSnapshot
from app.services.analysis.pattern_discoverer import PatternDiscoverer
from app.services.repository.access_service import RepositoryAccessService
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore
from tests.fakes.analysis import NOW, make_knowledge
from tests.fakes.patterns import describe, hundred_items, observed, pattern, thousand_items


@pytest.fixture
def repository(tmp_path):
    path = tmp_path / "patterns.db"
    store = SQLiteKnowledgeStore(path)
    yield store, RepositoryAccessService(store), path
    store.close()


def seed(store, access, path, items):
    store.save_objects([make_knowledge(item) for item in items])
    for item in items:
        access.save_content_analysis(item)
    with sqlite3.connect(path) as conn:
        conn.executemany(
            "UPDATE content_analyses SET created_at = ? WHERE knowledge_id = ?",
            [(item.first_observed_at.isoformat(), item.knowledge_id) for item in items],
        )


def counts(path):
    with sqlite3.connect(path) as conn:
        return tuple(
            conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in ("discovered_patterns", "pattern_snapshots")
        )


def test_query_boundaries_offsets_deletion_and_reanalysis(repository):
    store, access, path = repository
    cutoff = NOW - timedelta(days=30)
    items = [
        observed(0, at=cutoff),
        observed(1, at=cutoff.astimezone(timezone(timedelta(hours=7)))),
        observed(2, at=cutoff + timedelta(seconds=1)),
        observed(3, at=NOW),
        observed(4, at=NOW + timedelta(seconds=1)),
        observed(5),
    ]
    seed(store, access, path, items)
    store.delete_by_id("ko-5")
    access.save_content_analysis(observed(2, topic="Revised"))
    rows = access.list_pattern_items(cutoff, NOW)
    assert [row.knowledge_id for row in rows] == ["ko-2", "ko-3"]
    assert rows[0].first_observed_at == cutoff + timedelta(seconds=1)
    assert rows[0].themes == ["Revised"]
    assert rows[0].analyzed_at == NOW
    for start, end in [(NOW, cutoff), (NOW, NOW), (cutoff.replace(tzinfo=None), NOW)]:
        with pytest.raises(ValueError):
            access.list_pattern_items(start, end)


def test_discovery_round_trip_same_day_next_day_and_reopen(repository):
    store, access, path = repository
    seed(store, access, path, hundred_items())
    llm = MagicMock(structured_chat=MagicMock(side_effect=describe))
    clock = MagicMock(return_value=NOW)
    service = PatternDiscoverer(access, llm, PromptLoader(), clock=clock)
    first = service.discover_patterns()
    assert len(first) == 3 and counts(path) == (3, 3)
    assert access.get_pattern_history("missing") == []
    clock.return_value = NOW + timedelta(hours=1)
    second = service.discover_patterns()
    assert counts(path) == (3, 3)
    assert {p.pattern_id for p in first} == {p.pattern_id for p in second}
    assert all(p.first_detected == NOW for p in second)
    clock.return_value = NOW + timedelta(days=1)
    service.discover_patterns()
    assert counts(path) == (3, 6)
    reopened = SQLiteKnowledgeStore(path)
    try:
        history = RepositoryAccessService(reopened).get_pattern_history(first[0].pattern_id)
        assert [p.observed_at for p in history] == [
            NOW + timedelta(hours=1),
            NOW + timedelta(days=1),
        ]
        assert all(p.first_detected == NOW for p in history)
        assert history[0].evidence_ids == first[0].evidence_ids
    finally:
        reopened.close()


def test_daily_key_is_utc_and_stale_runs_cannot_overwrite(repository):
    _, access, path = repository
    p = pattern()
    access.save_discovered_patterns([p], NOW)
    offset_now = (NOW + timedelta(hours=1)).astimezone(timezone(timedelta(hours=14)))
    access.save_discovered_patterns([p], offset_now)
    assert counts(path) == (1, 1)
    before = access.get_pattern_history(p.pattern_id)
    with pytest.raises(ValueError, match="newer"):
        access.save_discovered_patterns([pattern("new", "theme:new"), p], NOW)
    assert counts(path) == (1, 1)  # Earlier inserts in the stale run also roll back.
    assert access.get_pattern_history(p.pattern_id) == before
    with pytest.raises(ValueError, match="unique"):
        access.save_discovered_patterns([p, p], NOW)
    with pytest.raises(ValueError):
        access.save_discovered_patterns([p], NOW.replace(tzinfo=None))


def test_snapshot_failure_rolls_back_current_and_history_tables(repository):
    _, access, path = repository
    p = pattern()
    access.save_discovered_patterns([p], NOW)
    before = access.get_pattern_history(p.pattern_id)
    with sqlite3.connect(path) as conn:
        conn.execute("""CREATE TRIGGER reject_snapshot BEFORE INSERT ON pattern_snapshots
                        WHEN NEW.pattern_id = 'broken'
                        BEGIN SELECT RAISE(ABORT, 'snapshot failure'); END""")
    revised = p.model_copy(update={"description": "Updated description"})
    with pytest.raises(sqlite3.IntegrityError, match="snapshot failure"):
        access.save_discovered_patterns(
            [revised, pattern("broken", "theme:broken")], NOW + timedelta(days=1)
        )
    assert counts(path) == (1, 1)
    assert access.get_pattern_history(p.pattern_id) == before
    with sqlite3.connect(path) as conn:
        payload = conn.execute("SELECT payload_json FROM discovered_patterns").fetchone()[0]
    assert "Updated description" not in payload


@pytest.mark.performance
def test_sqlite_to_patterns_for_thousand_objects_under_ten_seconds(repository):
    store, access, path = repository
    seed(store, access, path, thousand_items())
    llm = MagicMock(structured_chat=MagicMock(side_effect=describe))
    service = PatternDiscoverer(access, llm, PromptLoader(), clock=lambda: NOW)
    start = perf_counter()
    results = service.discover_patterns()
    elapsed = perf_counter() - start
    assert results and elapsed < 10
    assert counts(path) == (len(results), len(results))
    print(f"SQLite read + detection + fake LLM + atomic history, 1000 objects: {elapsed:.4f}s")


def test_daily_inputs_select_last_snapshot_before_next_utc_day(repository):
    _, access, path = repository
    midnight = datetime(2026, 12, 8, tzinfo=timezone.utc)
    before = midnight - timedelta(microseconds=1)
    a = pattern("a", "theme:a")
    access.save_discovered_patterns([a], before.astimezone(timezone(timedelta(hours=7))))
    revised = a.model_copy(update={"description": "New observation", "evidence_ids": ["ko-2"]})
    access.save_discovered_patterns([revised, pattern("b", "theme:b")], midnight)
    access.save_discovered_patterns(
        [pattern(f"future-{i}", f"theme:future-{i}") for i in range(12)],
        midnight + timedelta(days=1),
    )

    def read(day):
        return [
            PatternSnapshot.model_validate(p)
            for p in access.load_intelligence_inputs(day)["patterns"]
        ]

    assert read("2026-12-06") == []
    (old,) = read("2026-12-07")
    assert (old.pattern_id, old.observed_at) == ("a", before)
    assert (old.description, old.evidence_ids) == (a.description, a.evidence_ids)
    current, new = read("2026-12-08")
    assert (current.pattern_id, current.observed_at) == ("a", midnight)
    assert (current.description, current.evidence_ids) == (
        revised.description,
        revised.evidence_ids,
    )
    assert (new.pattern_id, new.observed_at) == ("b", midnight)
    assert counts(path) == (14, 15)


def test_daily_inputs_rank_unique_patterns_before_limit(repository):
    _, access, _ = repository
    rows = [pattern(f"p{i:02}", f"theme:{i}") for i in range(11)]
    access.save_discovered_patterns(rows, NOW)
    for i in range(1, 13):
        access.save_discovered_patterns([rows[-1]], NOW + timedelta(days=i))
    result = access.load_intelligence_inputs((NOW + timedelta(days=20)).date().isoformat())
    assert [p["pattern_id"] for p in result["patterns"]] == ["p10", *[f"p{i:02}" for i in range(9)]]


def test_legacy_patterns_require_provable_observation_time(repository, caplog):
    _, access, path = repository
    access.save_discovered_patterns(
        [pattern(key, f"theme:{key}") for key in ("known", "future", "invalid", "naive")], NOW
    )
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM pattern_snapshots")
        conn.executemany(
            "UPDATE discovered_patterns SET updated_at=? WHERE pattern_id=?",
            [
                ((NOW + timedelta(days=1)).isoformat(), "future"),
                ("not-a-time", "invalid"),
                (NOW.replace(tzinfo=None).isoformat(), "naive"),
            ],
        )
    result = access.load_intelligence_inputs(NOW.date().isoformat())
    assert [p["pattern_id"] for p in result["patterns"]] == ["known"]
    assert result["patterns"][0]["observed_at"] == NOW.isoformat()
    assert "pattern_id=invalid" in caplog.text and "pattern_id=naive" in caplog.text


def test_placeholder_rerun_keeps_history_and_rejects_missing_measurements(repository, monkeypatch):
    store, access, path = repository
    seed(store, access, path, [observed(0, 2)])
    clock = MagicMock(return_value=NOW - timedelta(days=1))
    llm = MagicMock()
    service = PatternDiscoverer(access, llm, PromptLoader(), clock=clock)
    # Old placeholders remain readable. Only explicit discovery writes a new observation.
    (candidate,) = service._detect([observed(0, 2)], 30, clock())
    key = candidate["pattern_id"]
    legacy = DiscoveredPattern(**candidate, description="...")
    access.save_discovered_patterns([legacy], clock())
    assert service.get_pattern_history(key)[0].description == "..."

    clock.return_value = NOW
    llm.structured_chat.return_value = PatternDescriptions(
        descriptions=[{"pattern_id": "P1", "description": "…"}]
    )
    (first,) = service.discover_patterns()
    assert "1 bài từ 1 nguồn" in first.description
    assert service.discover_patterns() == [first]
    history = service.get_pattern_history(key)
    assert [p.description for p in history] == ["...", first.description]
    assert counts(path) == (1, 2)

    del candidate["metrics"]["recent_count"]
    monkeypatch.setattr(service, "_detect", lambda *_: [candidate])
    with pytest.raises(ValueError, match="Insufficient measurements"):
        service.discover_patterns()
    assert service.get_pattern_history(key) == history
    assert counts(path) == (1, 2)
