"""Trusted, code-reviewed contracts. There are no live partner operations in 0.7."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from pydantic import BaseModel, ConfigDict


class Empty(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


@dataclass(frozen=True)
class Operation:
    host: str
    method: Literal["GET", "POST"]
    path: str
    response: type[BaseModel] | None
    params: type[BaseModel] = Empty
    body: type[BaseModel] | None = None
    auth: Literal["bearer", "none"] = "bearer"
    retry: bool = False
    idempotent: bool = False
    # The production transport only connects to a reviewed public IP with host TLS.
    address: str | None = None

    def check(self) -> None:
        if (
            not re.fullmatch(r"/[a-zA-Z0-9._~-]+(?:/[a-zA-Z0-9._~-]+)*", self.path)
            or any(p in {".", ".."} for p in self.path.split("/"))
            or self.method not in ("GET", "POST")
            or self.auth not in ("bearer", "none")
            or self.method == "GET"
            and (self.body is not None or self.idempotent)
        ):
            raise ValueError("Invalid operation contract")


OPERATIONS: Mapping[str, Operation] = MappingProxyType({})
