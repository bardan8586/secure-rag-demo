"""A tiny in-memory vector store. Thirteen documents do not need a database."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

import numpy as np


@dataclass
class Document:
    id: str
    title: str
    owner: str
    sensitivity: str
    text: str


@dataclass
class Hit:
    doc: Document
    score: float


def load_documents(path) -> list[Document]:
    return [Document(**d) for d in json.loads(open(path).read())]


_STOP = {"what", "do", "does", "the", "a", "an", "is", "are", "i", "get", "how", "many", "much", "any", "there",
         "of", "to", "in", "for", "and", "on", "my", "me", "we", "our", "be", "with", "can"}


def _content_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP}


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


class VectorStore:
    def __init__(self, docs: list[Document], embedder):
        self.docs = docs
        self.by_id = {d.id: d for d in docs}
        self.embedder = embedder
        self.matrix = embedder.embed([f"{d.title}. {d.text}" for d in docs])
        # sentence index, used by the no-key answer mode
        self.sentences: list[tuple[str, str]] = [(d.id, s) for d in docs for s in split_sentences(d.text)]
        self.sentence_matrix = embedder.embed([s for _, s in self.sentences])

    def search(self, query_vec: np.ndarray, k: int) -> list[Hit]:
        scores = self.matrix @ query_vec
        order = np.argsort(-scores)[:k]
        return [Hit(self.docs[i], float(scores[i])) for i in order]

    def best_sentences(self, query_vec: np.ndarray, doc_ids: set[str], k: int = 3,
                       query: str = "") -> list[tuple[str, str, float]]:
        scores = self.sentence_matrix @ query_vec
        # small keyword bonus so sentences that share words with the question win ties
        qwords = _content_words(query)
        if qwords:
            scores = scores + np.array([0.08 * len(qwords & _content_words(s)) for _, s in self.sentences])
        ranked = sorted(
            ((self.sentences[i][0], self.sentences[i][1], float(scores[i]))
             for i in range(len(self.sentences)) if self.sentences[i][0] in doc_ids),
            key=lambda x: -x[2],
        )
        return ranked[:k]
