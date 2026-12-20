"""Use the private storage CA without changing trust for other providers."""

import ssl
from typing import Any


def tls_options(ca: str) -> dict[str, Any]:
    if not ca:
        return {}
    return {"verify": ssl.create_default_context(cafile=ca), "trust_env": False}
