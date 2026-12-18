"""No question, answer, provider identifier or unsalted sender identity is archived."""

ZALO_DDL = [
    """CREATE TABLE IF NOT EXISTS zalo_events (
        event_id TEXT PRIMARY KEY,
        event_name TEXT NOT NULL,
        sender_ref TEXT NOT NULL,
        received_at TEXT NOT NULL,
        processed_at TEXT,
        status TEXT NOT NULL,
        qa_status TEXT,
        delivery_id TEXT,
        error_code TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS idx_zalo_events_received ON zalo_events(received_at DESC)",
]
