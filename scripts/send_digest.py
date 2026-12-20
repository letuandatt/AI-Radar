"""Publish a saved daily snapshot on the single scheduler with persistent SQLite."""

import argparse
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--date", help="Completed UTC day YYYY-MM-DD (default yesterday)")
    args = parser.parse_args(argv)
    today = datetime.now(timezone.utc).date()
    try:
        day = date.fromisoformat(args.date) if args.date is not None else today - timedelta(days=1)
        if day >= today or (args.date is not None and args.date != day.isoformat()):
            raise ValueError
    except ValueError:
        parser.error("Expected a completed UTC day in YYYY-MM-DD format")

    if args.dry_run:
        print(f"DRY RUN OK — digest pipeline for {day} requires digest_enabled and saved data.")
        return 0

    from app.config.settings import get_settings
    from app.core.logger import get_logger, initialize_logging
    from app.core.run_metrics import RunMetrics

    initialize_logging()
    settings = get_settings()
    if not settings.digest_enabled or not settings.notification.enabled_channels:
        return 0
    from app.services.repository.bootstrap import publish_digest

    logger = get_logger("scripts.send_digest")
    run = RunMetrics.start("digest")
    with run.context():
        logger.info("start", extra={"event": "run_start"})
        try:
            code = publish_digest(settings, day.isoformat(), run)
        except Exception:
            run.set(digest_status="unavailable")
            code = 1
        finally:
            run.finish()
            run.save_jsonl(settings.run_metrics_path)
        if code:
            logger.error(
                "Digest %s incomplete (%s). Review delivery history before retrying.",
                day,
                run.metrics.get("digest_status"),
            )
        return code


if __name__ == "__main__":
    sys.exit(main())
