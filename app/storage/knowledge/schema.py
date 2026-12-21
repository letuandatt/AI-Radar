"""SQLite schema definitions for Knowledge Repository storage.

Defines the DDL () for the knowledge_objects table and associated indexes.
This module is the single source of truth for the SQLite schema.
"""

import sqlite3

from app.storage.knowledge.notification_schema import NOTIFICATION_STATEMENTS
from app.storage.knowledge.zalo_schema import ZALO_DDL

# =============================================================================
# Table: knowledge_objects
# =============================================================================

KNOWLEDGE_OBJECTS_DDL = """
CREATE TABLE IF NOT EXISTS knowledge_objects (
    id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL,
    source_name TEXT NOT NULL,
    external_id TEXT,
    content_hash TEXT NOT NULL,
    source_url TEXT,
    title TEXT,
    content_text TEXT,
    metadata_json TEXT,
    fetched_at TIMESTAMP NOT NULL,
    published_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,
    parser_version TEXT DEFAULT '1.0.0',
    normalizer_version TEXT DEFAULT '1.0.0',
    extractor_version TEXT DEFAULT '1.0.0',
    github_stars INTEGER CHECK (github_stars IS NULL OR github_stars >= 0),
    deleted_at TIMESTAMP NULL DEFAULT NULL
);
"""

# =============================================================================
# Indexes
# =============================================================================

# Identity lookup for idempotent upsert (DATA-001)
IDX_IDENTITY_DDL = """
CREATE INDEX IF NOT EXISTS idx_knowledge_identity
ON knowledge_objects(source_type, source_name, external_id);
"""

# Content hash lookup for dedup
IDX_CONTENT_HASH_DDL = """
CREATE INDEX IF NOT EXISTS idx_knowledge_content_hash
ON knowledge_objects(content_hash);
"""

# Source filtering
IDX_SOURCE_IDENTITY_DDL = """
CREATE INDEX IF NOT EXISTS idx_source_identity
ON knowledge_objects(source_type, source_name);
"""

# Time-based queries
IDX_PUBLISHED_AT_DDL = """
CREATE INDEX IF NOT EXISTS idx_published_at
ON knowledge_objects(published_at);
"""

IDX_CREATED_AT_DDL = """
CREATE INDEX IF NOT EXISTS idx_created_at
ON knowledge_objects(created_at);
"""

IDX_UPDATED_AT_DDL = """
CREATE INDEX IF NOT EXISTS idx_updated_at
ON knowledge_objects(updated_at);
"""

# Composite: latest from source
IDX_RECENT_BY_SOURCE_DDL = """
CREATE INDEX IF NOT EXISTS idx_recent_by_source
ON knowledge_objects(source_type, source_name, published_at DESC);
"""

# =============================================================================
# Create table for LLM logs
# =============================================================================

CREATE_LLM_LOGS_TABLE = """
CREATE TABLE IF NOT EXISTS llm_logs (
    log_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt TEXT,
    response TEXT,
    tokens_in INTEGER,
    tokens_out INTEGER,
    latency_ms REAL,
    cost_usd REAL,
    status TEXT NOT NULL,
    error_type TEXT,
    error_message TEXT,
    prompt_name TEXT,
    prompt_version TEXT,
    request_id TEXT,
    attempt_no INTEGER,
    request_type TEXT,
    tokens_estimated INTEGER,
    created_at TIMESTAMP NOT NULL
);
"""

IDX_LLM_LOGS_CREATED_AT_DDL = """
CREATE INDEX IF NOT EXISTS idx_llm_logs_created_at 
ON llm_logs(created_at);
"""

IDX_LLM_LOGS_PROVIDER_CREATED_DDL = """
CREATE INDEX IF NOT EXISTS idx_llm_logs_provider_created ON llm_logs(provider, created_at);
"""


def migrate_llm_logs(conn: sqlite3.Connection) -> None:
    """Add usage fields without rewriting historical rows, inside the caller's transaction."""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(llm_logs)")}
    for name, kind in (
        ("request_id", "TEXT"),
        ("attempt_no", "INTEGER"),
        ("request_type", "TEXT"),
        ("tokens_estimated", "INTEGER"),
    ):
        if name not in existing:
            conn.execute(f"ALTER TABLE llm_logs ADD COLUMN {name} {kind}")


# =============================================================================
# Content Analysis Results
# =============================================================================

CREATE_CONTENT_ANALYSES_TABLE = """
CREATE TABLE IF NOT EXISTS content_analyses (
    analysis_id TEXT PRIMARY KEY,
    knowledge_id TEXT NOT NULL,
    analyzed_at TIMESTAMP NOT NULL,
    themes_json TEXT NOT NULL,
    entities_json TEXT NOT NULL,
    sentiment TEXT NOT NULL,
    key_claims_json TEXT NOT NULL,
    technical_depth TEXT NOT NULL,
    confidence REAL NOT NULL,
    created_at TIMESTAMP NOT NULL,
    FOREIGN KEY (knowledge_id) REFERENCES knowledge_objects(id)
);
"""

IDX_CONTENT_ANALYSES_CREATED_AT_DDL = """
CREATE INDEX IF NOT EXISTS idx_content_analyses_knowledge_id
ON content_analyses(knowledge_id);
"""

# =============================================================================
# Applied after legacy duplicate cleanup by SQLiteKnowledgeStore.
# =============================================================================

IDX_CONTENT_ANALYSES_IDENTITY_DDL = """
CREATE UNIQUE INDEX IF NOT EXISTS uq_content_analyses_knowledge_id
ON content_analyses(knowledge_id);
"""

# =============================================================================
# CROSS SOURCE GROUPS
# =============================================================================

CREATE_CROSS_SOURCE_GROUPS_TABLE = """
CREATE TABLE IF NOT EXISTS cross_source_groups (
    group_id TEXT PRIMARY KEY,
    time_window_days INTEGER NOT NULL CHECK (time_window_days > 0),
    topic TEXT NOT NULL,
    knowledge_ids_json TEXT NOT NULL,
    source_count INTEGER NOT NULL CHECK (source_count >= 2),
    sources_json TEXT NOT NULL,
    first_seen TIMESTAMP NOT NULL,
    last_seen TIMESTAMP NOT NULL,
    coverage_score REAL NOT NULL CHECK (coverage_score BETWEEN 0 AND 1),
    UNIQUE (time_window_days, topic)
);
"""

IDX_CONTENT_ANALYSES_WINDOW_DDL = """
CREATE INDEX IF NOT EXISTS idx_content_analyses_window
ON content_analyses(julianday(analyzed_at));
"""

# =============================================================================
# Discovered Patterns
# =============================================================================

CREATE_DISCOVERED_PATTERNS_TABLE = """
CREATE TABLE IF NOT EXISTS discovered_patterns (
    pattern_id TEXT PRIMARY KEY,
    topic TEXT NOT NULL,
    pattern_type TEXT NOT NULL CHECK (pattern_type IN ('emerging', 'recurring', 'declining')),
    time_window_days INTEGER NOT NULL CHECK (time_window_days >= 7),
    first_detected TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,
    payload_json TEXT NOT NULL,
    UNIQUE(topic, pattern_type, time_window_days)
);
"""

CREATE_PATTERN_SNAPSHOTS_TABLE = """
CREATE TABLE IF NOT EXISTS pattern_snapshots (
    pattern_id TEXT NOT NULL REFERENCES discovered_patterns(pattern_id),
    observation_date TEXT NOT NULL,
    observed_at TIMESTAMP NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY(pattern_id, observation_date)
);
"""

IDX_ANALYSIS_FIRST_OBSERVED_DDL = """
CREATE INDEX IF NOT EXISTS idx_analysis_first_observed
ON content_analyses(julianday(created_at));
"""

# =============================================================================
# Trend Identification
# =============================================================================

CREATE_TREND_RUNS_TABLE = """
CREATE TABLE IF NOT EXISTS trend_runs (
    week TEXT PRIMARY KEY,
    computed_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
"""

CREATE_TREND_SNAPSHOTS_TABLE = """
CREATE TABLE IF NOT EXISTS trend_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    week TEXT NOT NULL REFERENCES trend_runs(week),
    trend_id TEXT NOT NULL,
    trend_type TEXT NOT NULL CHECK (trend_type IN ('topic', 'source', 'entity')),
    trend_name TEXT NOT NULL,
    current_count INTEGER NOT NULL CHECK (current_count >= 0),
    baseline_count INTEGER NOT NULL CHECK (baseline_count >= 0),
    delta_percent REAL,
    trend_score REAL NOT NULL,
    computed_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    UNIQUE(week, trend_id)
);
"""

IDX_TREND_HISTORY = """
CREATE INDEX IF NOT EXISTS idx_trend_history ON trend_snapshots(trend_id, week);
"""

# =============================================================================
# Importance scores
# =============================================================================

CREATE_IMPORTANCE_SCORES_TABLE = """
CREATE TABLE IF NOT EXISTS importance_scores (
    knowledge_id TEXT PRIMARY KEY REFERENCES knowledge_objects(id) ON DELETE CASCADE,
    computed_at TEXT NOT NULL,
    final_score REAL NOT NULL CHECK (final_score BETWEEN 0 AND 1),
    components_json TEXT NOT NULL,
    llm_adjusted INTEGER NOT NULL CHECK (llm_adjusted IN (0, 1)),
    llm_score REAL CHECK (llm_score IS NULL OR llm_score BETWEEN 0 AND 1),
    payload_json TEXT NOT NULL
);
"""

# =============================================================================
# Daily insights
# =============================================================================

CREATE_INSIGHT_RUNS_TABLE = """
CREATE TABLE IF NOT EXISTS insight_runs (
    report_date TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
"""

CREATE_INSIGHTS_TABLE = """
CREATE TABLE IF NOT EXISTS insights (
    insight_id TEXT PRIMARY KEY,
    report_date TEXT NOT NULL REFERENCES insight_runs(report_date),
    insight_type TEXT NOT NULL CHECK (insight_type IN ('trend','pattern','connection','warning')),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    evidence_ids_json TEXT NOT NULL,
    citations_json TEXT NOT NULL,
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    generated_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
"""

IDX_INSIGHTS_DATE = """
CREATE INDEX IF NOT EXISTS idx_insights_date ON insights(report_date, insight_type);
"""

# =============================================================================
# Refined documents and digests are self-contained daily snapshots
# =============================================================================

CREATE_INTELLIGENCE_DOCUMENTS_TABLE = """
CREATE TABLE IF NOT EXISTS intelligence_documents (
    report_date TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    refined_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
"""

CREATE_DAILY_DIGESTS_TABLE = """
CREATE TABLE IF NOT EXISTS daily_digests (
    digest_id TEXT PRIMARY KEY,
    digest_date TEXT NOT NULL UNIQUE,
    generated_at TEXT NOT NULL,
    total_items INTEGER NOT NULL CHECK (total_items >= 0),
    sections_json TEXT NOT NULL,
    topic_groups_json TEXT NOT NULL,
    document_id TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
"""

# =============================================================================
# Reader feedback
# =============================================================================

CREATE_USER_FEEDBACK_TABLE = """
CREATE TABLE IF NOT EXISTS user_feedback (
    knowledge_id TEXT PRIMARY KEY REFERENCES knowledge_objects(id) ON DELETE CASCADE,
    rating TEXT NOT NULL CHECK (rating IN ('useful', 'not_useful')),
    updated_at TEXT NOT NULL
);
"""

# =============================================================================
# All DDL statements in execution order
# =============================================================================

# A new ticket supersedes any in-flight write for the same canonical ID.
PENDING_INDEX_UPDATES_DDL = """
CREATE TABLE IF NOT EXISTS pending_index_updates (
    ticket INTEGER PRIMARY KEY AUTOINCREMENT,
    knowledge_id TEXT NOT NULL UNIQUE REFERENCES knowledge_objects(id) ON DELETE CASCADE
);
"""

ALL_DDL_STATEMENTS: list[str] = [
    *NOTIFICATION_STATEMENTS,
    *ZALO_DDL,
    CREATE_USER_FEEDBACK_TABLE,
    CREATE_INTELLIGENCE_DOCUMENTS_TABLE,
    CREATE_DAILY_DIGESTS_TABLE,
    CREATE_INSIGHT_RUNS_TABLE,
    CREATE_INSIGHTS_TABLE,
    IDX_INSIGHTS_DATE,
    CREATE_IMPORTANCE_SCORES_TABLE,
    CREATE_TREND_RUNS_TABLE,
    CREATE_TREND_SNAPSHOTS_TABLE,
    IDX_TREND_HISTORY,
    CREATE_DISCOVERED_PATTERNS_TABLE,
    CREATE_PATTERN_SNAPSHOTS_TABLE,
    CREATE_CROSS_SOURCE_GROUPS_TABLE,
    CREATE_LLM_LOGS_TABLE,
    IDX_LLM_LOGS_CREATED_AT_DDL,
    IDX_LLM_LOGS_PROVIDER_CREATED_DDL,
    CREATE_CONTENT_ANALYSES_TABLE,
    IDX_ANALYSIS_FIRST_OBSERVED_DDL,
    IDX_CONTENT_ANALYSES_WINDOW_DDL,
    IDX_CONTENT_ANALYSES_CREATED_AT_DDL,
    KNOWLEDGE_OBJECTS_DDL,
    PENDING_INDEX_UPDATES_DDL,
    IDX_IDENTITY_DDL,
    IDX_CONTENT_HASH_DDL,
    IDX_SOURCE_IDENTITY_DDL,
    IDX_PUBLISHED_AT_DDL,
    IDX_CREATED_AT_DDL,
    IDX_UPDATED_AT_DDL,
    IDX_RECENT_BY_SOURCE_DDL,
]
