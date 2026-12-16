"""QA settings are validated before a provider or repository is needed."""

import pytest
from pydantic import ValidationError

from app.config.qa import QAConfig
from app.config.settings import Settings


def test_default_policy_is_valid_and_frozen():
    policy = QAConfig()
    assert policy.default_top_k == 8
    assert policy.max_top_k == 20
    assert policy.weight_relevance + policy.weight_freshness == 1
    with pytest.raises(ValidationError):
        policy.max_top_k = 12


@pytest.mark.parametrize(
    "settings",
    [
        {"weight_freshness": 0.4},
        {"weight_relevance": float("nan")},
        {"default_top_k": 10, "max_top_k": 9},
        {"min_answer_chars": 101, "max_answer_chars": 100},
        {"max_question_chars": 0},
        {"max_question_chars": 4001},
        {"max_concurrent_answers": 9},
        {"unknown": 1},
    ],
)
def test_invalid_policy_rejected(settings):
    with pytest.raises(ValidationError):
        QAConfig(**settings)


def test_nested_settings_from_environment(monkeypatch):
    monkeypatch.setenv("QA", '{"max_question_chars": 512, "default_top_k": 4}')
    settings = Settings(
        _env_file=None,
        groq_api_key="",
        cohere_api_key="",
        qdrant_url="http://localhost:6333",
        qdrant_api_key="",
    )
    assert settings.qa == QAConfig(max_question_chars=512, default_top_k=4)
