"""Provision the first administrator interactively from the project root."""

import sys
import time
import warnings
from getpass import GetPassWarning, getpass
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.services.email.models import normalize_email
from app.services.identity.credentials import hash_password
from app.storage.knowledge.identity_store import IdentityStore


class Location(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    sqlite_path: Path = Path("app/storage/knowledge/knowledge.db")


def main() -> int:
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
