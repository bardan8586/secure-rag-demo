import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("AUTHZ_BACKEND", "local")
os.environ["LLM_API_KEY"] = ""  # tests never call a paid or remote model

from app.main import Engine  # noqa: E402

USERS = ["alice", "hannah", "finn", "casey"]


@pytest.fixture(scope="session")
def engine():
    return Engine()
