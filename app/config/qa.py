"""Immutable limits shared by query analysis, retrieval and answer generation."""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.config.importance import Unit


class QAConfig(BaseModel):
    """Validate the QA policy when loading application settings."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    max_question_chars: int = Field(default=1000, ge=1, le=4000)
    default_top_k: int = Field(default=8, ge=1, le=20)
    max_top_k: int = Field(default=20, ge=1, le=50)
    retrieve_multiplier: int = Field(default=3, ge=1, le=5)
    max_context_items: int = Field(default=8, ge=1, le=20)
    max_context_chars: int = Field(default=12_000, ge=1000, le=50_000)
    chars_per_item: int = Field(default=2_000, ge=200, le=10_000)

    weight_relevance: Unit = 0.75
    weight_freshness: Unit = 0.25
    freshness_decay_days: int = Field(default=30, ge=1, le=3650)
    freshness_max_boost: Unit = 0.2
    max_items_per_source: int = Field(default=2, ge=1, le=10)

    min_answer_chars: int = Field(default=40, ge=1)
    max_answer_chars: int = Field(default=4000, ge=100)
    max_concurrent_answers: int = Field(default=2, ge=1, le=8)

    @model_validator(mode="after")
    def validate_weights(self) -> Self:
        """Reject incompatible ranking weights and inconsistent limits."""
        if abs(self.weight_relevance + self.weight_freshness - 1.0) > 1e-12:
            raise ValueError("QA ranking weights must sum to 1")
        if self.default_top_k > self.max_top_k:
            raise ValueError("default_top_k cannot exceed max_top_k")
        if self.min_answer_chars > self.max_answer_chars:
            raise ValueError("min_answer_chars cannot exceed max_answer_chars")
        return self
