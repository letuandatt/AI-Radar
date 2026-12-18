"""Isolate the auth router. The full middleware is exercised by the session tests."""

from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.auth import router
from app.services.identity.registration import Registration
from app.storage.knowledge.identity_store import IdentityStore


@pytest.fixture
def app(tmp_path):
    api = FastAPI()
    api.include_router(router)
    store = IdentityStore(tmp_path / "db")
    store.bootstrap("owner@example.org", "example", 1)
    api.state.registration = Registration(store, b"a" * 32, Mock())
    return api


def test_public_reply_and_validation(app):
    client = TestClient(app)
    reg = app.state.registration
    path = "/api/v1/auth/register"

    def send(address):
        return client.post(path, json={"email": address})

    first = send("ReadER@example.org")
    assert first.status_code == 202
    assert first.json() == send("OWNER@example.org").json()
    with reg.store.connection(write=True) as db:
        db.execute("UPDATE accounts SET status='disabled'")
    assert first.json() == send("owner@example.org").json()
    assert reg.sender.call_count == 1
    email, token = reg.sender.call_args.args
    assert email == "reader@example.org" and token not in first.text
    data = dict(token=token, password="a sufficiently long password", display_name=" Reader ")
    verify = "/api/v1/auth/verify-email"
    for change in [
        dict(role="admin"),
        dict(user_id="1"),
        dict(status="active"),
        dict(display_name="x\n"),
        dict(password="too short"),
    ]:
        assert client.post(verify, json=data | change).status_code == 422
    assert client.post(verify, json=data).status_code == 201
    assert client.post(verify, json=data).status_code == 400
    assert first.json() == send(email).json()
    assert reg.sender.call_count == 1
    app.state.registration = None
    assert send(email).status_code == 403
    assert client.post(verify, json=data).status_code == 403


def test_mail_unavailable_and_rate_limit(app, caplog):
    app.state.registration.sender.side_effect = ValueError("secret-marker")
    api = TestClient(app)
    for i in range(11):
        response = api.post("/api/v1/auth/register", json={"email": f"r{i}@example.org"})
        assert response.status_code == (202 if i < 10 else 429)
    assert "secret-marker" not in caplog.text
    with app.state.registration.store.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 1
