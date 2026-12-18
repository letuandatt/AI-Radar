import pytest
from pydantic import BaseModel, ConfigDict

from app.integrations.external import operations
from app.integrations.external.config import ExternalAPIConfig
from app.integrations.external.operations import Operation

HOST = "partner.example.org"


class Data(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str = ""


@pytest.fixture
def contracts(monkeypatch):
    specs = {
        "read": Operation(HOST, "GET", "/private-read", Data, params=Params, retry=True),
        "write": Operation(HOST, "POST", "/write", Data, body=Data),
        "safe": Operation(HOST, "POST", "/safe", Data, body=Data, retry=True, idempotent=True),
        "empty": Operation(HOST, "POST", "/empty", None, auth="none"),
    }
    monkeypatch.setattr(operations, "OPERATIONS", specs)
    return specs


@pytest.fixture
def config(contracts):
    return ExternalAPIConfig(
        enabled=True,
        base_url="https://" + HOST,
        allowed_hosts=(HOST,),
        allowed_operations=tuple(contracts),
        auth_token="dummy-token",
    )
