"""Prompt references are exact, reversible and confined to one request."""

import pytest

from app.prompts.id_mapper import IdMapper


def test_first_seen_ids_are_reused_without_sharing_request_state():
    ids = IdMapper("E", ["alpha", "alpha", "beta"])
    assert ids.encode_many(["beta", "alpha", "beta"]) == ["E2", "E1", "E2"]
    assert ids.decode_many(["E2", "E1"]) == ["beta", "alpha"]
    assert IdMapper("E", ["other"]).decode("E1") == "other"
    assert ids.decode("E1") == "alpha"


@pytest.mark.parametrize("invalid", ["P1", "P4", "E2", "P02", "p2", "original", ""])
def test_only_exact_aliases_in_this_batch_are_accepted(invalid):
    ids = IdMapper("P", ["original", "next"], offset=1)
    assert ids.decode("P2") == "original"
    with pytest.raises(ValueError, match="unknown"):
        ids.decode(invalid)
