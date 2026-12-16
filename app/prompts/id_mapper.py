"""Short, reversible references scoped to a single model request."""

from collections.abc import Iterable
from typing import Literal


class IdMapper:
    """Assign one alias per distinct ID, retaining first-seen order."""

    def __init__(
        self, prefix: Literal["E", "P", "B"], ids: Iterable[str], *, offset: int = 0
    ) -> None:
        self._aliases = {
            key: f"{prefix}{index}"
            for index, key in enumerate(dict.fromkeys(ids), start=offset + 1)
        }
        self._originals = {alias: key for key, alias in self._aliases.items()}

    def encode(self, key: str) -> str:
        return self._aliases[key]

    def decode(self, alias: str) -> str:
        try:
            return self._originals[alias]
        except KeyError:
            raise ValueError("Model returned an unknown reference ID") from None

    def encode_many(self, ids: Iterable[str]) -> list[str]:
        return [self.encode(key) for key in ids]

    def decode_many(self, aliases: Iterable[str]) -> list[str]:
        return [self.decode(alias) for alias in aliases]
