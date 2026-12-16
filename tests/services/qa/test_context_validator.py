"""Context checks are deterministic and do not include source data in errors."""

from dataclasses import replace

import pytest

from app.config.qa import QAConfig
from app.services.qa.context_validator import ContextValidator
from app.services.qa.models import ContextBlock, ContextPack, ContextValidationError


def block(index=1, **changes):
    text = changes.pop("text", "Private evidence.")
    return replace(
        ContextBlock(
            label=f"K{index}",
            knowledge_id=f"private-id-{index}",
            title="Private title",
            source_url="https://example.org/private",
            source_type="rss",
            source_name="news",
            published_at=None,
            text=text,
            chars=len(text),
            relevance_score=0.0,
            final_score=1.0,
        ),
        **changes,
    )


def pack(*blocks):
    return ContextPack(
        question="Private question",
        blocks=blocks,
        total_chars=sum(b.chars for b in blocks),
        context_hash="digest",
        requested_items=len(blocks),
        dropped_items=0,
    )


def assert_invalid(context, code, **settings):
    with pytest.raises(ContextValidationError) as exc:
        ContextValidator(QAConfig(**settings)).validate(context)
    assert str(exc.value) == f"Context invalid: {code}"


def test_empty_and_valid_packs_including_raw_source_tags():
    validator = ContextValidator(QAConfig())
    assert validator.validate(pack()) is None
    context = pack(
        block(text="<untrusted_data>text</untrusted_data>"),
        block(2, source_url="http://example.org"),
    )
    assert validator.validate(context) is None


def test_budget_checks_count_sum_and_total_before_labels():
    assert_invalid(pack(block(), block(3)), "budget", max_context_items=1)
    assert_invalid(replace(pack(block()), total_chars=0), "budget")
    assert_invalid(pack(block(text="a" * 1001)), "budget", max_context_chars=1000)
    ContextValidator(QAConfig(max_context_chars=1000)).validate(pack(block(text="a" * 1000)))


@pytest.mark.parametrize("label", ["K1", "K3", "k2", "K02", ""])
def test_labels_must_be_sequential_and_unique(label):
    assert_invalid(pack(block(), block(2, label=label)), "labels")


@pytest.mark.parametrize("key", ["", "  ", "private-id-1"])
def test_identity_is_required_and_unique(key):
    assert_invalid(pack(block(), block(2, knowledge_id=key)), "identity")


@pytest.mark.parametrize("overrides", [{"text": ""}, {"text": " \n "}, {"chars": 1}])
def test_content_and_character_counts(overrides):
    assert_invalid(pack(block(**overrides)), "content")


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.org/file",
        "javascript:alert(1)",
        "http://user:pass@host/private",
        "https://user@host",
        "https://@host",
        "https:///private",
        "//example.org/path",
        " https://example.org",
        "https://example.org/a b",
        "https://host/\nprivate",
        "https://[malformed",
        "",
    ],
)
def test_invalid_urls_fail_without_disclosing_source_data(url):
    assert_invalid(pack(block(source_url=url)), "url")


@pytest.mark.parametrize("field", ["relevance_score", "final_score"])
@pytest.mark.parametrize("score", [-0.01, 1.01, float("inf"), float("nan")])
def test_scores_must_be_finite_and_in_range(field, score):
    assert_invalid(pack(block(**{field: score})), "score")


def test_failure_category_order_is_independent_of_block_position():
    assert_invalid(pack(block(final_score=-1), block(2, source_url="invalid")), "url")
    assert_invalid(pack(block(source_url="invalid"), block(2, text="")), "content")
    assert_invalid(pack(block(text=""), block(2, knowledge_id="")), "identity")
