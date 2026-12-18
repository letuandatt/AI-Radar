"""Provision the first administrator interactively from the project root."""

import argparse
import sys
import time
import warnings
from getpass import GetPassWarning, getpass
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.api.config import WebConfig
from app.models.read_scope import ReadScope
from app.services.email.models import normalize_email
from app.services.feedback.migration import migrate
from app.services.identity.credentials import hash_password
from app.services.identity.reviews import approve, snapshot
from app.storage.knowledge.identity_store import IdentityStore


class Location(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    sqlite_path: Path = Path("app/storage/knowledge/knowledge.db")


def review() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--admin-id", required=True)
    args = parser.parse_args(sys.argv[2:])
    try:
        store = IdentityStore(Location().sqlite_path)
        scope = ReadScope(
            frozenset((s.source_type, s.source_name) for s in WebConfig().public_sources)
        )
        with store.connection() as db:
            preview = snapshot(db, args.date, scope)
        print(preview.digest.model_dump_json(indent=2))
        print("SHA-256", preview.fingerprint)
        if input("Check all prose, evidence and links. Type APPROVE to publish: ") != "APPROVE":
            return 2
        approve(store, args.date, scope, args.admin_id, preview.fingerprint)
    except Exception:
        print(
            "Review failed. Check evidence, source permissions and administrator.", file=sys.stderr
        )
        return 1
    print("Digest approved.")
    return 0


def transfer() -> int:
    parser = argparse.ArgumentParser(description="Stop the web server and all writers first.")
    parser.add_argument("--owner-id", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--backup", type=Path, help="New private SQLite backup path")
    args = parser.parse_args(sys.argv[2:])
    try:
        report = migrate(IdentityStore(Location().sqlite_path), args.owner_id, backup=args.backup)
        print(report)
        return int(bool(report.missing or report.invalid))
    except Exception:
        print(
            "Migration failed. Verify owner, run --dry-run and use a new backup path.",
            file=sys.stderr,
        )
        return 1


def main() -> int:
    if sys.argv[1:2] == ["migrate-feedback"]:
        return transfer()
    if sys.argv[1:2] == ["review-digest"] and sys.stdin.isatty():
        return review()
    if sys.argv[1:] != ["bootstrap-admin"] or not sys.stdin.isatty():
        print(
            "Run python -m scripts.manage_accounts bootstrap-admin in a terminal.", file=sys.stderr
        )
        return 2
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            email = normalize_email(getpass("Administrator email (hidden): "))
            password = getpass("Password (15–128 characters): ")
            if password != getpass("Repeat password: "):
                raise ValueError
        uid = IdentityStore(Location().sqlite_path).bootstrap(
            email, hash_password(password), int(time.time())
        )
    except Exception:
        print(
            "Bootstrap failed. Check input, database access and existing accounts.", file=sys.stderr
        )
        return 1
    print("Administrator created. Owner ID:", uid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
