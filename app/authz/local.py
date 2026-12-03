"""A small in-process ReBAC evaluator.

It reads the same `schema.zed` and relationships file that SpiceDB uses and
supports the subset of the schema language this project needs:
  relation r: type1 | type2
  permission p = a + b->c + ...   (unions of relations, permissions and arrows)

It is deterministic and returns the relationship path that granted access,
which makes the demo easy to explain. For anything bigger, use SpiceDB.
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from .base import Decision
from .relationships import Relationship, load_relationships

_DEF = re.compile(r"definition\s+(\w+)\s*\{([^{}]*)\}", re.S)
_REL = re.compile(r"^\s*relation\s+(\w+)\s*:\s*(.+?)\s*$", re.M)
_PERM = re.compile(r"^\s*permission\s+(\w+)\s*=\s*(.+?)\s*$", re.M)


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


class Schema:
    def __init__(self, text: str):
        self.relations: dict[str, dict[str, list[str]]] = {}
        self.permissions: dict[str, dict[str, list[tuple[str, str | None]]]] = {}
        for name, body in _DEF.findall(_strip_comments(text)):
            self.relations[name] = {
                r: [t.strip() for t in types.split("|")] for r, types in _REL.findall(body)
            }
            perms = {}
            for p, expr in _PERM.findall(body):
                if any(op in expr for op in ("&", " - ")):
                    raise ValueError(f"Only unions are supported in the local evaluator: {p} = {expr}")
                terms = []
                for term in expr.split("+"):
                    term = term.strip()
                    if "->" in term:
                        left, right = term.split("->")
                        terms.append((left.strip(), right.strip()))
                    else:
                        terms.append((term, None))
                perms[p] = terms
            self.permissions[name] = perms

    def validate(self, rels: list[Relationship]) -> None:
        for r in rels:
            allowed = self.relations.get(r.resource_type, {}).get(r.relation)
            if allowed is None:
                raise ValueError(f"Unknown relation in {r}")
            if r.subject_type not in allowed:
                raise ValueError(f"Subject type {r.subject_type} not allowed in {r}")


class LocalAuthorizer:
    name = "in-process ReBAC (same schema as SpiceDB)"

    def __init__(self, schema_path: str | Path, relationships_path: str | Path):
        self.schema = Schema(Path(schema_path).read_text())
        self.relationships = load_relationships(relationships_path)
        self.schema.validate(self.relationships)
        self._index: dict[tuple[str, str, str], list[tuple[str, str]]] = defaultdict(list)
        for r in self.relationships:
            self._index[(r.resource_type, r.resource_id, r.relation)].append((r.subject_type, r.subject_id))

    # ---- core evaluation -------------------------------------------------
    def _resolve(self, rtype: str, rid: str, name: str, user: str, depth: int = 0) -> list[str] | None:
        """Return a path proving user has `name` on rtype:rid, or None."""
        if depth > 10:
            return None
        if name in self.schema.permissions.get(rtype, {}):
            for left, right in self.schema.permissions[rtype][name]:
                if right is None:
                    sub = self._resolve(rtype, rid, left, user, depth + 1)
                    if sub is not None:
                        return sub
                else:
                    for stype, sid in self._index.get((rtype, rid, left), []):
                        sub = self._resolve(stype, sid, right, user, depth + 1)
                        if sub is not None:
                            return [f"{rtype}:{rid}", left] + sub
            return None
        # plain relation
        for stype, sid in self._index.get((rtype, rid, name), []):
            if stype == "user" and sid == user:
                return [f"{rtype}:{rid}", name, f"user:{sid}"]
        return None

    def _grants(self, document_id: str) -> list[str]:
        """Who could see this doc, in plain words (used to explain a block)."""
        out = []
        for (rtype, rid, rel), subjects in self._index.items():
            if rtype != "document" or rid != document_id:
                continue
            for stype, sid in subjects:
                if rel == "shared_with":
                    out.append(f"{sid} (shared directly)")
                elif rel == "company_wide":
                    out.append("all employees")
                elif rel == "department":
                    out.append(f"{sid} team")
                elif rel == "confidential_to":
                    out.append(f"{sid} managers")
        return out

    # ---- public API ------------------------------------------------------
    def explain(self, user_id: str, document_id: str) -> Decision:
        path = self._resolve("document", document_id, "view", user_id)
        if path is not None:
            return Decision(True, " → ".join(path), path)
        grants = ", ".join(self._grants(document_id)) or "nobody"
        return Decision(False, f"no relationship path from user:{user_id}. Visible to: {grants}", [])

    def check(self, user_id: str, document_id: str) -> Decision:
        return self.explain(user_id, document_id)

    def check_many(self, user_id: str, document_ids: list[str]) -> dict[str, Decision]:
        return {d: self.check(user_id, d) for d in document_ids}
