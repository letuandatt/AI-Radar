"""QA contracts shared across retrieval, answer generation and delivery."""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal, Protocol, Self
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.config.importance import Unit
from app.config.qa import QAConfig

SUPPORTED_SOURCE_TYPES = ("rss", "github", "huggingface")
MAX_KEYWORDS = 8
Intent = Literal["find", "explain", "compare", "latest", "other"]


class QAError(Exception):
    """Expected QA failure with a message safe to expose to callers."""


class QARequestError(QAError):
    """Invalid user request."""


class QANotFoundError(QAError):
    """The requested context item does not exist."""


class QAUnavailableError(QAError):
    """A required provider or retrieval service is unavailable."""


class ContextValidationError(QAError):
    """Context failed structural validation."""


class AnswerValidationError(QAError):
    """An answer failed validation. Only the failure code is safe to expose."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class QueryAnalysisOutput(BaseModel):
    """Bounded provider output without trusted request metadata."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    normalized_query: str = Field(min_length=1, max_length=1000)
    keywords: list[str] = Field(default_factory=list, max_length=MAX_KEYWORDS)
    entities: list[str] = Field(default_factory=list, max_length=8)
    source_types: list[str] = Field(default_factory=list, max_length=4)
    time_range_days: int | None = Field(default=None, ge=1, le=3650)
    intent: Intent = "find"
    confidence: Unit


# A request for the "latest" news alone does not specify a lookback window.
_TIME_WINDOW = re.compile(
    r"\b(?P<count>\d+)[ -]*(?P<unit>days?|weeks?|ngày|tuần)\b"
    r"|\b\d+[ -]*(?:months?|years?|tháng|năm)\b"
    r"|\b(?:one|a|một) (?:day|week|month|year|ngày|tuần|tháng|năm)\b"
    r"|\b(?:last|past|this|previous)\s+(?:day|week|month|year)\b"
    r"|\b(?:tuần|tháng|năm)\s+(?:này|qua|trước)\b"
    r"|\b(?:today|yesterday|hôm nay|hôm qua)\b",
    re.IGNORECASE,
)


class QueryAnalysis(QueryAnalysisOutput):
    """Validated search input including the original question and local provenance."""

    question: str = Field(min_length=1)
    # Fallback preserves the full question, even with a raised request limit.
    normalized_query: str = Field(min_length=1)
    confidence: Unit = 0.0
    used_fallback: bool = False
    analyzed_at: AwareDatetime

    @field_validator("keywords")
    @classmethod
    def clean_keywords(cls, values: list[str]) -> list[str]:
        """Retain distinct nonempty keywords in first-seen order."""
        return list(dict.fromkeys(value.lower() for value in values if value))

    @field_validator("source_types")
    @classmethod
    def allowed_sources(cls, values: list[str]) -> list[str]:
        """Discard unsupported provider guesses without rejecting a useful query."""
        return list(dict.fromkeys(v for v in values if v in SUPPORTED_SOURCE_TYPES))

    @model_validator(mode="after")
    def check_query(self, info: ValidationInfo) -> Self:
        """Apply the request's length policy and discard ungrounded time filters."""
        config = info.context if isinstance(info.context, QAConfig) else QAConfig()
        if max(len(self.question), len(self.normalized_query)) > config.max_question_chars:
            raise ValueError("Query exceeds configured length")
        # A fabricated name would exclude valid hits when used as a metadata filter.
        text = self.question.casefold()
        self.entities = list(dict.fromkeys(e for e in self.entities if e and e.casefold() in text))
        if self.time_range_days is not None:
            period = _TIME_WINDOW.search(self.question)
            if not period:
                self.time_range_days = None
            elif period["count"]:
                days = 7 if period["unit"].lower() in {"week", "weeks", "tuần"} else 1
                if int(period["count"]) * days != self.time_range_days:
                    self.time_range_days = None
        return self


@dataclass(frozen=True)
class Candidate:
    """A knowledge item with the raw score supplied by retrieval."""

    knowledge_id: str
    title: str
    source_url: str | None
    source_type: str
    source_name: str
    published_at: datetime | None
    snippet: str
    base_score: float
    retrieval_method: str
    content_hash: str | None = None


@dataclass(frozen=True)
class RankedCandidate:
    """A candidate ranked relative to this request's result set.

    The immutable, 1-based rank identifies the original ranking position.
    Context selection preserves it even when filtering leaves gaps.
    """

    candidate: Candidate
    relevance_score: float
    freshness_score: float
    final_score: float
    rank: int


@dataclass(frozen=True)
class ContextBlock:
    """One citable excerpt. Text stays raw until the prompt is built."""

    label: str
    knowledge_id: str
    title: str
    source_url: str
    source_type: str
    source_name: str
    published_at: datetime | None
    text: str
    chars: int
    relevance_score: float
    final_score: float


@dataclass(frozen=True)
class ContextPack:
    """Immutable request context with counts before and after assembly."""

    question: str
    blocks: tuple[ContextBlock, ...]
    total_chars: int
    context_hash: str
    requested_items: int
    dropped_items: int

    def is_empty(self) -> bool:
        return not self.blocks


class AnswerDraft(BaseModel):
    """Structured model output before grounding and citation checks."""

    # Keep Python defaults for local refusals, but require complete structured
    # generation. Otherwise Ollama can return just {"confidence": 1.0}.
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        allow_inf_nan=False,
        json_schema_extra={
            "required": ["answer", "citation_ids", "confidence", "insufficient_context"]
        },
    )

    answer: str = Field(default="", max_length=4000)
    citation_ids: list[str] = Field(default_factory=list, max_length=8)
    confidence: float = Field(ge=0, le=1)
    insufficient_context: bool = False


class AnswerModel(Protocol):
    """Generate one draft using the injected answer provider."""

    def generate(self, prompt: str) -> AnswerDraft: ...


@dataclass(frozen=True, repr=False)
class RAGResult:
    """Request-local result. Context time includes analysis and retrieval."""

    analysis: QueryAnalysis
    pack: ContextPack
    prompt: str
    draft: AnswerDraft
    retrieval_time_ms: float
    context_time_ms: float
    answer_time_ms: float

    @property
    def answered(self) -> bool:
        return not self.draft.insufficient_context and bool(self.draft.answer)


def is_valid_citation_url(value: str) -> bool:
    """Reject unsafe citation links before URL parsing can strip whitespace."""
    if (
        not value
        or "\\" in value
        or any(char.isspace() or ord(char) < 33 or ord(char) == 127 for char in value)
    ):
        return False
    try:
        parsed = urlsplit(value)
        # urlsplit defers invalid and out-of-range port errors until attribute access.
        _ = parsed.port
        return (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        return False


def _citation_url(value: str) -> str:
    if not is_valid_citation_url(value):
        raise ValueError("Expected an absolute HTTP(S) URL without credentials")
    return value


CitationURL = Annotated[str, AfterValidator(_citation_url)]


class AnswerCitation(BaseModel):
    """Source metadata for one declared label, without the retrieved excerpt."""

    model_config = ConfigDict(extra="forbid")

    label: str
    knowledge_id: str
    title: str
    source_url: CitationURL
    source_type: str
    source_name: str
    published_at: AwareDatetime | None = None
    relevance_score: Unit = 0.0


class QAAnswer(BaseModel):
    """Formatted answer for QA consumers, independent of the chat transport."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    question: str
    status: Literal["answered", "insufficient_context"]
    answer: str
    citations: list[AnswerCitation] = Field(default_factory=list)
    confidence: Unit
    context_items: int = Field(ge=0)
    retrieval_time_ms: float = Field(ge=0)
    answer_time_ms: float = Field(ge=0)


class ChatCitation(BaseModel):
    """A source link for the web chat citation panel."""

    model_config = ConfigDict(extra="forbid")

    knowledge_id: str
    title: str
    url: CitationURL
    relevance_score: Unit
    label: str | None = None


class ChatResponse(BaseModel):
    """Final chat payload shared by JSON responses and SSE done events."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    answer: str
    citations: list[ChatCitation] = Field(default_factory=list)
    grounded: bool
    confidence: Unit


@dataclass(frozen=True)
class ChatStreamEvent:
    """One event before SSE framing."""

    event: Literal["meta", "token", "done", "error"]
    data: dict[str, Any]
