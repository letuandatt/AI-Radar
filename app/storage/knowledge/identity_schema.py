"""Identity migrations use their own version, independent of the repository."""

VERSION = 1
DDL = (
    """CREATE TABLE accounts (
 id TEXT PRIMARY KEY NOT NULL, email_key TEXT UNIQUE NOT NULL,
 display_name TEXT NOT NULL, password_hash TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('user','admin')),
 status TEXT NOT NULL CHECK(status IN ('active','disabled')),
 auth_version INTEGER NOT NULL DEFAULT 1, email_verified_at INTEGER NOT NULL,
 created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)""",
    """CREATE TABLE identity_state (
 id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL,
 owner_id TEXT REFERENCES accounts(id), activated_at INTEGER,
 session_epoch INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE web_sessions (
 token_hash BLOB PRIMARY KEY NOT NULL, account_id TEXT NOT NULL REFERENCES accounts(id),
 auth_version INTEGER NOT NULL, epoch INTEGER NOT NULL, created_at INTEGER NOT NULL,
 last_active INTEGER NOT NULL, expires_at INTEGER NOT NULL, revoked_at INTEGER)""",
    "CREATE INDEX sessions_by_account ON web_sessions(account_id)",
    "CREATE INDEX sessions_by_expiry ON web_sessions(expires_at)",
    """CREATE TABLE account_challenges (
 token_hash BLOB PRIMARY KEY NOT NULL, purpose TEXT NOT NULL CHECK(purpose IN ('register','reset')),
 email_key TEXT, account_id TEXT REFERENCES accounts(id), auth_version INTEGER,
 expires_at INTEGER NOT NULL, consumed_at INTEGER,
 CHECK((purpose='register' AND email_key IS NOT NULL AND account_id IS NULL)
    OR (purpose='reset' AND account_id IS NOT NULL AND auth_version IS NOT NULL)))""",
    "CREATE INDEX challenges_by_address ON account_challenges(email_key,purpose)",
    """CREATE TABLE security_events (
 id INTEGER PRIMARY KEY, occurred_at INTEGER NOT NULL, actor_id TEXT REFERENCES accounts(id),
 target_id TEXT REFERENCES accounts(id), action TEXT NOT NULL, outcome TEXT NOT NULL,
 request_id TEXT NOT NULL)""",
    """CREATE TABLE identity_limits (
 bucket BLOB PRIMARY KEY NOT NULL, hits INTEGER NOT NULL, expires_at INTEGER NOT NULL)""",
    "CREATE INDEX identity_limit_expiry ON identity_limits(expires_at)",
)
