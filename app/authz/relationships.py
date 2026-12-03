"""Load relationships written in SpiceDB's `resource#relation@subject` format."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_LINE = re.compile(r"^(\w+):([\w-]+)#(\w+)@(\w+):([\w-]+)$")


@dataclass(frozen=True)
class Relationship:
    resource_type: str
    resource_id: str
    relation: str
    subject_type: str
    subject_id: str

    def __str__(self) -> str:
        return f"{self.resource_type}:{self.resource_id}#{self.relation}@{self.subject_type}:{self.subject_id}"


def load_relationships(path: str | Path) -> list[Relationship]:
    rels: list[Relationship] = []
    for raw in Path(path).read_text().splitlines():
        line = raw.split("#", 1)[0] if raw.lstrip().startswith("#") else raw
        line = line.strip()
        if not line:
            continue
        m = _LINE.match(line)
        if not m:
            raise ValueError(f"Bad relationship line: {raw!r}")
        rels.append(Relationship(*m.groups()))
    return rels
