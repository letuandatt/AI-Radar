from app.services.ops.health import HealthService, Probe


def test_freshness_and_impact():
    clock = [0]
    enabled = [True]
    service = HealthService(
        [
            Probe("sqlite", True, lambda: True),
            Probe("qdrant", True, lambda: enabled[0]),
            Probe("bm25", False, lambda: False),
            Probe("mail", False, None),
        ],
        clock=lambda: clock[0],
    )
    assert service.report().status == "unavailable"
    service.refresh()
    assert service.report().status == "degraded"
    assert service.report().checks[-1].reason == "disabled"
    clock[0] += 16
    assert not service.report().fresh and service.report().status == "unavailable"
    enabled[0] = False
    service.refresh()
    assert service.report().fresh and service.report().status == "unavailable"


def test_errors_are_codes():
    def failure():
        raise TimeoutError("private@example.org")

    service = HealthService([Probe("qdrant", True, failure)])
    service.refresh()
    report = service.report()
    assert report.checks[0].reason == "timeout" and "private" not in report.model_dump_json()
