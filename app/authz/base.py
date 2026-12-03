"""Common types for authorizers."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class Decision:
    allowed: bool
    reason: str          # one line a human can read
    path: list[str]      # relationship path, e.g. ["document:x", "shared_with", "user:finn"]


class Authorizer(Protocol):
    name: str

    def check(self, user_id: str, document_id: str) -> Decision: ...

    def check_many(self, user_id: str, document_ids: list[str]) -> dict[str, Decision]: ...
