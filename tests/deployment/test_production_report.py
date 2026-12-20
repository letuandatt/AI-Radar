import json

import pytest

from scripts.production_report import Report, arguments


def test_report_excludes_payloads(capsys):
    def bad():
        raise RuntimeError("private@example.org?cookie=tokentest")

    r = Report("online")
    r.check("network", bad)
    r.record("admin", "skipped", "no_session")
    assert r.finish() == 1
    out = capsys.readouterr().out
    assert "private" not in out and "tokentest" not in out
    assert json.loads(out)["checks"][0]["detail"] == "check_failed"


def test_invalid_arguments(capsys):
    with pytest.raises(SystemExit) as err:
        arguments().parse_args(["--manifest", "safe", "--password", "secret"])
    assert err.value.code == 2 and "secret" not in capsys.readouterr().err
