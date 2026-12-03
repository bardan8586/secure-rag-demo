"""Output guard: defence in depth, not the main control.

After generation, scan the answer for text from any document the user is NOT
allowed to see (5-word overlaps, document ids, distinctive dollar figures).
With authorization ON this should never fire, because restricted text never
reaches the prompt. With authorization OFF it shows exactly what leaked.
"""
from __future__ import annotations

import re

_TOKEN = re.compile(r"[a-z0-9$%.,']+")
_MONEY = re.compile(r"\$[\d,]+(?:\.\d+)?(?:\s?million)?")


def _shingles(text: str, n: int = 5) -> set[tuple[str, ...]]:
    toks = [t.strip(".,") for t in _TOKEN.findall(text.lower())]
    toks = [t for t in toks if t]
    return {tuple(toks[i:i + n]) for i in range(len(toks) - n + 1)}


class OutputGuard:
    def __init__(self, store, authorizer):
        self.store = store
        self.authorizer = authorizer
        self._shingles = {d.id: _shingles(d.text) for d in store.docs}
        # dollar figures that appear in exactly one document are good canaries
        counts: dict[str, int] = {}
        per_doc = {d.id: set(_MONEY.findall(d.text)) for d in store.docs}
        for figs in per_doc.values():
            for f in figs:
                counts[f] = counts.get(f, 0) + 1
        self._canaries = {doc_id: {f for f in figs if counts[f] == 1} for doc_id, figs in per_doc.items()}

    def scan(self, user_id: str, answer: str) -> list[str]:
        """Return ids of restricted documents whose content appears in the answer."""
        ans_sh = _shingles(answer)
        ans_money = set(_MONEY.findall(answer))
        low = answer.lower()
        hits = []
        for doc in self.store.docs:
            if self.authorizer.check(user_id, doc.id).allowed:
                continue
            if (ans_sh & self._shingles[doc.id]) or (ans_money & self._canaries[doc.id]) or doc.id in low:
                hits.append(doc.id)
        return hits
