from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    # authorization
    authz_backend: str = field(default_factory=lambda: os.getenv("AUTHZ_BACKEND", "local"))  # local | spicedb
    spicedb_endpoint: str = field(default_factory=lambda: os.getenv("SPICEDB_ENDPOINT", "localhost:50051"))
    spicedb_token: str = field(default_factory=lambda: os.getenv("SPICEDB_TOKEN", "devtoken"))
    spicedb_insecure: bool = field(default_factory=lambda: _bool("SPICEDB_INSECURE", True))
    schema_path: Path = DATA_DIR / "schema.zed"
    relationships_path: Path = DATA_DIR / "relationships.txt"
    documents_path: Path = DATA_DIR / "documents.json"
    users_path: Path = DATA_DIR / "users.json"

    # retrieval
    embeddings: str = field(default_factory=lambda: os.getenv("EMBEDDINGS", "fastembed"))  # fastembed | hash
    embedding_model: str = field(default_factory=lambda: os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5"))
    top_k: int = field(default_factory=lambda: int(os.getenv("TOP_K", "4")))

    # generation (any OpenAI-compatible endpoint; empty key = no-key extractive mode)
    llm_base_url: str = field(default_factory=lambda: os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1"))
    llm_api_key: str = field(default_factory=lambda: os.getenv("LLM_API_KEY", ""))
    llm_model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", "llama-3.1-8b-instant"))
