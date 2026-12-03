"""Local embeddings. Default is fastembed (small ONNX model, runs on CPU, no API
cost). The `hash` option is a tiny bag-of-words fallback for very low memory."""
from __future__ import annotations

import hashlib
import os
import re

import numpy as np

_WORD = re.compile(r"[a-z0-9]+")


class HashEmbedder:
    name = "hashing bag-of-words (fallback)"

    def __init__(self, dim: int = 512):
        self.dim = dim

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        for w in _WORD.findall(text.lower()):
            h = int(hashlib.md5(w.encode()).hexdigest(), 16)
            v[h % self.dim] += 1.0
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.stack([self._vec(t) for t in texts])

    def embed_query(self, text: str) -> np.ndarray:
        return self._vec(text)


class FastEmbedder:
    def __init__(self, model: str):
        from fastembed import TextEmbedding

        self.name = f"fastembed {model}"
        # threads=1 keeps memory low enough for a 512 MB free instance
        self._model = TextEmbedding(model_name=model, threads=1,
                                    cache_dir=os.getenv("MODEL_CACHE_DIR") or None)

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.array(list(self._model.embed(texts)), dtype=np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return np.array(list(self._model.query_embed(text))[0], dtype=np.float32)


def get_embedder(settings):
    if settings.embeddings == "hash":
        return HashEmbedder()
    return FastEmbedder(settings.embedding_model)
