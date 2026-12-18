import sys
from unittest.mock import Mock

import pytest
from argon2 import PasswordHasher

from app.api.config import WebConfig
from app.api.factory import create_app
from app.storage.knowledge.identity_store import IdentityStore
from scripts import manage_accounts

CONFIG = dict(auth_mode="accounts", csrf_secret="a" * 32, public_origin="http://localhost:5173")


@pytest.mark.parametrize(
    "change",
    [
        dict(username="u", password="x" * 16),
        dict(host="0.0.0.0"),
        dict(public_origin=""),
        dict(csrf_secret="short"),
        dict(origins=[]),
        dict(allowed_hosts=["*"]),
        dict(allowed_hosts=["outside.test"]),
        dict(username="u"),
    ],
)
def test_invalid_settings(change):
    with pytest.raises(ValueError):
        WebConfig(_env_file=None, **(CONFIG | change))


def test_schema_and_modes(tmp_path, monkeypatch):
    db = IdentityStore(tmp_path / "store")
    monkeypatch.setenv("SQLITE_PATH", str(db.path))
    assert create_app(config=WebConfig(_env_file=None)).openapi()["paths"]
    assert not db.path.exists()
    db.prepare()
    cfg = WebConfig(_env_file=None, **CONFIG)
    with pytest.raises(RuntimeError):
        create_app(identity=db, config=cfg)
    db.bootstrap("admin@example.org", "test-hash", 100)
    assert create_app(identity=db, config=cfg)
    assert create_app(identity=db, config=WebConfig(_env_file=None))
    with db.connection(write=True) as conn:
        conn.execute("UPDATE identity_state SET activated_at=1")
    with pytest.raises(RuntimeError):
        create_app(identity=db, config=WebConfig(_env_file=None))


def test_interactive_bootstrap(tmp_path, monkeypatch, capsys):
    path = tmp_path / "cli.db"
    monkeypatch.setenv("SQLITE_PATH", str(path))
    monkeypatch.setattr(sys, "argv", ["manage", "bootstrap-admin"])
    monkeypatch.setattr(sys, "stdin", Mock(isatty=lambda: False))
    assert manage_accounts.main() == 2 and not path.exists()
    monkeypatch.setattr(sys, "stdin", Mock(isatty=lambda: True))
    email, pw = "CLI@example.org", "  only for testing   "
    monkeypatch.setattr(manage_accounts, "getpass", Mock(side_effect=[email, pw, pw] * 2))
    assert manage_accounts.main() == 0
    assert manage_accounts.main() == 1
    with IdentityStore(path).connection() as db:
        row = db.execute("SELECT * FROM accounts").fetchone()
        assert row["email_key"] == email.lower() and row["role"] == "admin"
        assert PasswordHasher().verify(row["password_hash"], pw)
    output = str(capsys.readouterr()).lower()
    assert email.lower() not in output and pw not in output and pw.encode() not in path.read_bytes()
