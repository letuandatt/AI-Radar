"""Additive history schema for the shared repository database."""

NOTIFICATION_DDL = """
CREATE TABLE IF NOT EXISTS notification_deliveries (
    delivery_id TEXT PRIMARY KEY,
    notification_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    channel TEXT NOT NULL,
    recipient TEXT NOT NULL,
    status TEXT NOT NULL,
    provider_message_id TEXT,
    error_code TEXT,
    attempt_key TEXT NOT NULL,
    attempts INTEGER NOT NULL CHECK (attempts >= 1),
    retryable INTEGER NOT NULL DEFAULT 0,
    next_retry_at TEXT,
    digest_date TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(notification_id, channel, recipient)
);
CREATE INDEX IF NOT EXISTS idx_notification_deliveries_created
    ON notification_deliveries(created_at DESC, delivery_id);
CREATE INDEX IF NOT EXISTS idx_notification_deliveries_notification
    ON notification_deliveries(notification_id);
CREATE TABLE IF NOT EXISTS notification_pauses (
    channel TEXT PRIMARY KEY CHECK (channel IN ('log','email','zalo'))
);
CREATE TABLE IF NOT EXISTS digest_publications (
    digest_date TEXT PRIMARY KEY,
    digest_id TEXT NOT NULL,
    selected_at TEXT NOT NULL
);
"""
NOTIFICATION_STATEMENTS = [sql.strip() for sql in NOTIFICATION_DDL.split(";") if sql.strip()]
