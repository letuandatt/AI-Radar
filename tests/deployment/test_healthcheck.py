from unittest.mock import Mock

import pytest

from scripts.verify_deployment import check_metrics


def test_metrics_rejects_degraded_and_closes_session(monkeypatch):
    client = Mock()
    client.post.return_value.status_code = 204
    monkeypatch.setattr("scripts.verify_deployment.login", Mock())
    monkeypatch.setattr(
        "scripts.verify_deployment.body",
        Mock(
            side_effect=[
                {
                    "scope": "process",
                    "gauges": {"repository_items": {"": 2}},
                    "counters": {"http_requests_total": {"": 1}},
                },
                {"status": "degraded", "checks": [], "fresh": True},
            ]
        ),
    )
    with pytest.raises(ValueError):
        check_metrics(client, {})
    client.post.assert_called_once_with("/api/v1/auth/logout", json={})
