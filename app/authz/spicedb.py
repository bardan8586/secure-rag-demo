"""SpiceDB backend. SpiceDB makes the decision; the local evaluator only
supplies the human-readable path for the UI (SpiceDB's CheckPermission
returns yes/no, not a path)."""
from __future__ import annotations

import time
from pathlib import Path

from .base import Decision
from .local import LocalAuthorizer
from .relationships import load_relationships


class SpiceDBAuthorizer:
    name = "SpiceDB"

    def __init__(self, endpoint: str, token: str, schema_path: str | Path, relationships_path: str | Path,
                 insecure: bool = True):
        from authzed.api.v1 import Client, InsecureClient  # imported lazily

        self._client = InsecureClient(endpoint, token) if insecure else Client(endpoint, token)
        self._explainer = LocalAuthorizer(schema_path, relationships_path)
        # SpiceDB may still be starting (docker compose starts both at once), so retry for ~30s.
        for attempt in range(15):
            try:
                self._bootstrap(Path(schema_path).read_text(), load_relationships(relationships_path))
                break
            except Exception:
                if attempt == 14:
                    raise
                time.sleep(2)

    def _bootstrap(self, schema: str, rels) -> None:
        from authzed.api.v1 import (ObjectReference, Relationship, RelationshipUpdate, SubjectReference,
                                    WriteRelationshipsRequest, WriteSchemaRequest)

        self._client.WriteSchema(WriteSchemaRequest(schema=schema))
        updates = [
            RelationshipUpdate(
                operation=RelationshipUpdate.Operation.OPERATION_TOUCH,
                relationship=Relationship(
                    resource=ObjectReference(object_type=r.resource_type, object_id=r.resource_id),
                    relation=r.relation,
                    subject=SubjectReference(object=ObjectReference(object_type=r.subject_type,
                                                                    object_id=r.subject_id)),
                ),
            )
            for r in rels
        ]
        resp = self._client.WriteRelationships(WriteRelationshipsRequest(updates=updates))
        self._zedtoken = resp.written_at

    def check(self, user_id: str, document_id: str) -> Decision:
        from authzed.api.v1 import (CheckPermissionRequest, CheckPermissionResponse, Consistency,
                                    ObjectReference, SubjectReference)

        resp = self._client.CheckPermission(CheckPermissionRequest(
            resource=ObjectReference(object_type="document", object_id=document_id),
            permission="view",
            subject=SubjectReference(object=ObjectReference(object_type="user", object_id=user_id)),
            consistency=Consistency(fully_consistent=True),
        ))
        allowed = resp.permissionship == CheckPermissionResponse.PERMISSIONSHIP_HAS_PERMISSION
        local = self._explainer.explain(user_id, document_id)
        if allowed == local.allowed:
            return local
        # SpiceDB is the source of truth; say so if the explainer disagrees.
        return Decision(allowed, "decided by SpiceDB (no local path)", [])

    def check_many(self, user_id: str, document_ids: list[str]) -> dict[str, Decision]:
        return {d: self.check(user_id, d) for d in document_ids}
