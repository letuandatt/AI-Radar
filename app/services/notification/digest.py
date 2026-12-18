"""Publish a completed UTC day without running the synthesis pipeline."""

from collections.abc import Callable

from app.core.run_metrics import RunMetrics
from app.services.digest.formatter import digest_message
from app.services.digest.generator import DailyDigestGenerator

from .service import NotificationService


def publish(
    generator: DailyDigestGenerator,
    service: Callable[[], NotificationService],
    day: str,
    run: RunMetrics,
) -> int:
    run.set(digest_target_date=day, digest_sent=False)
    try:
        digest = generator.get_digest(day) or generator.generate(day, rebuild=False)
    except LookupError:
        run.set(digest_status="not_ready")
        return 1
    run.set(digest_items=digest.total_items)
    if not digest.total_items:
        run.set(digest_status="empty")
        return 0
    results = service().send(digest_message(digest))
    counts = dict.fromkeys(
        ["accepted", "failed", "unknown", "skipped", "not_configured", "sending"], 0
    )
    failed = False
    for result in results:
        counts["skipped" if result.reused else result.status] += 1
        if result.status not in ("accepted", "skipped") or (
            result.status == "skipped"
            and result.error_code
            not in (
                "inactive",
                "unsupported_kind",
                "no_consent",
                "not_public",
                "account_inactive",
                "paused",
            )
        ):
            failed = True
    run.set(
        **counts,
        digest_sent=bool(counts["accepted"]),
        digest_status="incomplete" if failed else "complete",
    )
    return int(failed)
