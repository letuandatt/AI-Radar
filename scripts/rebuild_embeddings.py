"""Offline repair of BM25 and live vectors. Stop writers and back up first.

By default, inspect SQLite read-only. --apply embeds every live article using
the configured provider. Existing Qdrant points are never bulk-deleted.
"""

import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def live_count(path: Path) -> int:
    """Do not create an empty database if the configured volume is missing."""
    uri = path.resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return db.execute(
            "SELECT COUNT(*) FROM knowledge_objects WHERE deleted_at IS NULL"
        ).fetchone()[0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Show the plan (default)")
    mode.add_argument("--apply", action="store_true", help="Rebuild BM25 and upsert live vectors")
    parser.add_argument("--batch-size", type=int, default=32)
    args = parser.parse_args(argv)
    if not 1 <= args.batch_size <= 96:
        parser.error("--batch-size must be between 1 and 96")

    from app.config.settings import get_settings

    try:
        settings = get_settings()
        count = live_count(settings.sqlite_path)
        if not count:
            raise ValueError("Empty repository")
        print(
            f"Live articles: {count}, provider: {settings.embedding_provider}, "
            f"batch size: {args.batch_size}"
        )
        if not args.apply:
            print("DRY RUN: no index writes or provider calls. Use --apply after backup.")
            return 0

        from app.services.repository.bootstrap import build_repository_config
        from app.services.repository.index_sync import BatchIndexSync
        from app.services.repository.initializer import RepositoryInitializer

        repo = RepositoryInitializer(build_repository_config(settings))
        try:
            repo.initialize(skip_bm25_load=True)
            indexed = BatchIndexSync(repo).flush(rebuild=True, batch_size=args.batch_size)
            if indexed != count:
                raise RuntimeError("Live count changed during rebuild")
            print(f"BM25 documents: {repo.bm25_index.document_count}, vectors upserted: {indexed}")
        finally:
            repo.shutdown()
        return 0
    except Exception as error:
        print(
            f"Index repair failed ({type(error).__name__}). Check settings, data and services.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
