"""Runs only when SPICEDB_ENDPOINT is set (docker compose, or a local
`spicedb serve-testing`). Checks SpiceDB and the in-process evaluator agree
on every user and document."""
import os

import pytest

from app.config import Settings

pytestmark = pytest.mark.skipif(not os.getenv("SPICEDB_ENDPOINT"), reason="SPICEDB_ENDPOINT not set")


def test_spicedb_matches_local_evaluator(engine):
    from app.authz import LocalAuthorizer
    from app.authz.spicedb import SpiceDBAuthorizer

    s = Settings()
    spice = SpiceDBAuthorizer(s.spicedb_endpoint, s.spicedb_token, s.schema_path, s.relationships_path)
    local = LocalAuthorizer(s.schema_path, s.relationships_path)
    for user in ["alice", "hannah", "finn", "casey", "raj", "mei", "mallory"]:
        for doc in engine.store.docs:
            assert spice.check(user, doc.id).allowed == local.check(user, doc.id).allowed, (user, doc.id)
