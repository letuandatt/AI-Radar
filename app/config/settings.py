from datetime import time
from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.config.importance import ImportanceConfig
from app.config.notification import NotificationConfig, notification_settings
from app.config.qa import QAConfig
from app.integrations.external.config import ExternalAPIConfig, external_settings

DEFAULT_LLM_MAX_PROMPT_TOKENS = 12_000
LLMProviderName = Literal["ollama", "groq"]


class LLMConfig(BaseModel):
    """Validate provider selection without loading environment variables or opening clients."""

    model_config = ConfigDict(hide_input_in_errors=True)

    groq_api_key: SecretStr = SecretStr("")
    llm_primary_provider: LLMProviderName = Field(
        default="ollama",
        description="Primary LLM provider ('ollama' or 'groq').",
    )
    llm_fallback_providers: list[LLMProviderName] = Field(
        default_factory=list,
        strict=True,
        description="Optional single fallback, distinct from the primary provider.",
    )
    groq_model: str = Field(
        default="qwen/qwen3.8-27b",
        description="Groq model name.",
    )
    ollama_model: str = Field(
        default="qwen3:4b",
        description="Ollama model name.",
    )

    @property
    def provider_order(self) -> tuple[LLMProviderName, ...]:
        """Return the primary followed by the optional fallback."""
        return (self.llm_primary_provider, *self.llm_fallback_providers)

    @model_validator(mode="after")
    def validate_providers(self) -> Self:
        """Check the entire chain before any provider is constructed."""
        for index, name in enumerate(self.llm_fallback_providers):
            if index > 0 or name == self.llm_primary_provider:
                raise ValueError(f"Invalid llm_fallback_providers.{index}")

        if "ollama" in self.provider_order and not self.ollama_model.strip():
            raise ValueError("Invalid ollama_model")
        if "groq" in self.provider_order:
            if not self.groq_api_key.get_secret_value().strip():
                raise ValueError("Invalid groq_api_key")
            if not self.groq_model.strip():
                raise ValueError("Invalid groq_model")
        return self


class Settings(BaseSettings, LLMConfig):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        dotenv_filtering="match_prefix",
    )

    # Owned and validated by the standalone MCP process. Do not consume its secrets here.
    mcp_enabled: str | bool | None = Field(default=None, exclude=True)
    mcp_transport: str | None = Field(default=None, exclude=True)
    mcp_host: str | None = Field(default=None, exclude=True)
    mcp_port: str | int | None = Field(default=None, exclude=True)
    mcp_server_name: str | None = Field(default=None, exclude=True)
    mcp_auth_token: SecretStr | None = Field(default=None, exclude=True, repr=False)
    mcp_allowed_origins: str | None = Field(default=None, exclude=True)
    mcp_allowed_source_names: str | None = Field(default=None, exclude=True)
    mcp_allow_remote_embedding: str | bool | None = Field(default=None, exclude=True)
    mcp_max_response_bytes: str | int | None = Field(default=None, exclude=True)
    mcp_snippet_chars: str | int | None = Field(default=None, exclude=True)

    external_api: ExternalAPIConfig = Field(default_factory=ExternalAPIConfig)
    external_api_enabled: bool | None = Field(default=None, exclude=True)
    external_api_base_url: str | None = Field(default=None, exclude=True, repr=False)
    external_api_allowed_hosts: list[str] | None = Field(default=None, exclude=True)
    external_api_allowed_operations: list[str] | None = Field(default=None, exclude=True)
    external_api_auth_token: SecretStr | None = Field(default=None, exclude=True, repr=False)
    external_api_timeout: float | None = Field(default=None, exclude=True)
    external_api_max_attempts: int | None = Field(default=None, exclude=True)
    external_api_max_response_bytes: int | None = Field(default=None, exclude=True)
    _map_external = model_validator(mode="before")(external_settings)

    notification: NotificationConfig = Field(default_factory=NotificationConfig)
    # Register flat keys with both built-in sources, keeping extra="forbid".
    notification_enabled_channels: str | None = Field(default=None, exclude=True)
    notification_max_attempts: int | None = Field(default=None, exclude=True)
    notification_retry_backoff_seconds: int | None = Field(default=None, exclude=True)
    notification_history_limit: int | None = Field(default=None, exclude=True)
    _map_notifications = model_validator(mode="before")(notification_settings)
    zalo_recipient_id: str = Field(default="", repr=False, exclude=True)

    importance: ImportanceConfig = Field(default_factory=ImportanceConfig)
    qa: QAConfig = Field(default_factory=QAConfig)

    cohere_api_key: str = Field(repr=False)

    qdrant_url: str
    qdrant_api_key: str = Field(repr=False)
    qdrant_ca_cert: str = ""
    metrics_enabled: bool = True
    acquisition_schedule_enabled: bool = True

    # Zalo OA is an optional delivery channel: batch jobs (update/digest) must
    # bootstrap without it. Empty values are rejected where Zalo is used.
    zalo_app_id: str = Field(default="", repr=False, exclude=True)
    zalo_app_secret: str = Field(default="", repr=False, exclude=True)
    zalo_access_token: str = Field(default="", repr=False, exclude=True)
    zalo_webhook_secret: str = Field(default="", repr=False, exclude=True)

    zalo_oa_id: str = Field(default="", repr=False, exclude=True)
    zalo_owner_id: str = Field(default="", repr=False, exclude=True)
    zalo_id_hash_key: SecretStr = Field(default=SecretStr(""), repr=False, exclude=True)
    zalo_webhook_enabled: bool = False
    zalo_replay_seconds: int = Field(default=300, ge=1, le=3600)
    zalo_worker_count: int = Field(default=1, ge=1, le=8)
    zalo_queue_size: int = Field(default=8, ge=1, le=100)
    zalo_user_per_minute: int = Field(default=5, ge=1, le=120)
    zalo_global_per_minute: int = Field(default=10, ge=1, le=240)
    zalo_allow_remote_qa: bool = False

    # --- LLM Config ---
    llm_daily_budget_usd: float = Field(
        default=10.0,
        description="Daily LLM spending budget in USD.",
    )
    llm_alert_percent: float = Field(
        default=0.8,
        description="Budget alert threshold as a fraction of the daily budget (0.0-1.0).",
    )
    llm_rate_limit_rpm: float = Field(
        default=60.0,
        description="Chain-level rate limit in requests per minute (0 disables).",
    )
    llm_rate_limit_wait_timeout: float = Field(
        default=30.0,
        description="Max seconds to wait for a rate limiter token before failing a call.",
    )
    llm_max_prompt_tokens: int = Field(
        default=DEFAULT_LLM_MAX_PROMPT_TOKENS,
        gt=0,
        description="Maximum estimated input tokens per gateway request.",
    )
    llm_max_concurrent: int = Field(
        default=4,
        description="Max concurrent LLM calls per analysis batch (semaphore limit).",
    )
    llm_batch_size: int = Field(
        default=50,
        description="Extraction chunk size: checkpoint and budget are revisited per chunk.",
    )

    # --- Relevance Gate (deterministic pre-LLM filter) ---
    gate_enabled: bool = Field(
        default=True,
        description="Run the relevance gate between normalization and extraction.",
    )
    gate_min_content_length: int = Field(
        default=50,
        description="Minimum content length in chars (0 disables the rule).",
    )
    gate_max_article_age_days: float | None = Field(
        default=None,
        description="Reject articles older than this many days (None disables freshness).",
    )
    gate_topic_keywords: list[str] = Field(
        default_factory=list,
        description="Topic keywords requiring at least one match (empty = rule off).",
    )

    # --- LLM budget limits (pre-request enforcement) ---
    llm_daily_token_limit: int | None = Field(
        default=None,
        description="Max LLM tokens per day across all workloads (None disables).",
    )
    llm_daily_request_limit: int | None = Field(
        default=None,
        description="Max LLM requests per day across all workloads (None disables).",
    )

    # --- Digest (D1) ---
    digest_enabled: bool = Field(
        default=False,
        description="Deliver the daily digest (False keeps the scheduled job as a no-op).",
    )
    digest_max_items: int = Field(
        default=10,
        description="Max ranked insights included in one digest.",
    )

    # --- Run metrics (P1.9) ---
    backup_path: Path | None = None
    run_metrics_path: Path = Field(
        default=Path("app/storage/metrics/run_metrics.jsonl"),
        description="JSONL file receiving one metrics line per batch run.",
    )

    # --- Storage paths (E2) ---
    sqlite_path: Path = Field(
        default=Path("app/storage/knowledge/knowledge.db"),
        description="SQLite knowledge database file path.",
    )
    bm25_index_path: Path = Field(
        default=Path("app/storage/search/bm25_index.pkl"),
        description="BM25 index pickle file path (rebuilt from SQLite when missing).",
    )

    # --- Embedding (E3) ---
    embedding_provider: str = Field(
        default="ollama",
        description="Embedding provider ('ollama' or 'cohere').",
    )
    ollama_base_url: str = Field(
        default="http://localhost:11434",
        description="Ollama server base URL (used by LLM and embedding providers).",
    )

    rss_sources: list[dict[str, str]] = Field(
        default_factory=list,
        description="List of RSS sources. Each item must be a dict with 'name' and 'url' keys.",
        examples=[[{"name": "techcrunch", "url": "https://techcrunch.com/feed/"}]],
    )

    fetch_timeout: float = Field(
        default=10.0, description="Timeout in seconds for HTTP requests made by fetchers."
    )

    github_repositories: list[dict[str, str]] = Field(
        default_factory=list,
        description="List of GitHub repositories. "
        "Each item must be a dict with 'name', 'owner', and 'repo' keys.",
        examples=[[{"name": "fastapi", "owner": "tiangolo", "repo": "fastapi"}]],
    )

    github_token: str | None = Field(
        default=None,
        description="GitHub Personal Access Token for authenticated API requests"
        " (increases rate limits).",
    )

    hf_sources: list[dict[str, str]] = Field(
        default_factory=list,
        description="List of Hugging Face sources. "
        "Each item must be a dict with 'name', 'resource_id', "
        "and 'source_type' ('dataset' or 'model') keys.",
        examples=[
            [
                {
                    "name": "bert_base",
                    "resource_id": "google-bert/bert-base-uncased",
                    "source_type": "model",
                }
            ]
        ],
    )

    hf_token: str | None = Field(
        default=None, description="Hugging Face API Token for authenticated requests."
    )

    acquisition_schedule_time: time = Field(
        default=time(6, 0),
        description="Time of day to run acquisition pipeline (HH:MM). Default: 06:00.",
    )

    acquisition_run_on_startup: bool = Field(
        default=False,
        description="Run acquisition pipeline immediately on application startup (dev only). "
        "Startup only initializes infrastructure; ingestion is triggered by the scheduled job.",
    )

    knowledge_update_enabled: bool = Field(
        default=True,
        description="Chain the processing pipeline onto the acquisition job "
        "(acquisition → processing → repository).",
    )

    processing_state_path: Path = Field(
        default=Path("app/storage/processing_state.json"),
        description="File path for the processing checkpoint state.",
    )

    scheduler_state_path: Path = Field(
        default=Path("app/storage/scheduler_state.json"),
        description="File path persisting per-job last-run dates (daily guard).",
    )

    # --- Discovery Config ---
    github_discovery_enabled: bool = Field(
        default=False,
        description="Enable GitHub discovery (trending repos + new repos by topic)",
    )

    github_discovery_topics: list[str] = Field(
        default_factory=lambda: ["llm", "agents", "rag", "machine-learning"],
        description="Topics to search for new GitHub repositories",
    )

    github_discovery_min_stars: int = Field(
        default=20,
        description="Minimum stars for discovered GitHub repos",
    )

    github_discovery_trending_since: str = Field(
        default="weekly",
        description="Trending period: daily, weekly, or monthly",
    )

    hf_discovery_enabled: bool = Field(
        default=False,
        description="Enable HuggingFace discovery (daily papers + trending)",
    )

    hf_discovery_papers_limit: int = Field(
        default=20,
        description="Maximum number of daily papers to fetch",
    )

    hf_discovery_trending_limit: int = Field(
        default=20,
        description="Maximum number of trending models/datasets to fetch",
    )

    hf_discovery_papers_date: str | None = Field(
        default=None,
        description="Specific date for papers fetch (YYYY-MM-DD). Only used when mode='by_date'. "
        "Defaults to today if None.",
    )

    # --- Weekly trend identification ---
    trend_min_count: int = Field(
        default=3,
        ge=1,
        description="Minimum current-week count for returned trends; snapshots remain unfiltered.",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
