from types import SimpleNamespace

import pytest

from scripts.verify_production import main, permitted


def test_staging_only(monkeypatch):
    args = SimpleNamespace(base_url="https://staging.invalid", chat=True)
    spec = dict(synthetic=True, query="example")
    monkeypatch.setenv("RADAR_STAGING_ORIGIN", args.base_url)
    assert not permitted(args, dict(version="staging"), spec)
    spec["allow_one_chat"] = True
    assert permitted(args, dict(version="staging"), spec)
    assert not permitted(args, dict(version="1.0.0"), spec)
    monkeypatch.delenv("RADAR_STAGING_ORIGIN")
    assert not permitted(args, dict(version="staging"), spec)


@pytest.mark.parametrize("flag", ["--chat", "--mcp"])
def test_explicit_synthetic_required(monkeypatch, flag):
    monkeypatch.setattr(
        "sys.argv", ["verify", "--manifest", "plan", "--base-url", "https://t", flag]
    )
    with pytest.raises(SystemExit) as err:
        main()
    assert err.value.code == 2
