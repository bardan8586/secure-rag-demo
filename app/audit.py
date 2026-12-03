"""Append-only audit log: who asked what, which documents were retrieved,
allowed or blocked, and why. Kept in memory for the demo (and optionally
written as JSON lines to AUDIT_LOG_PATH)."""
from __future__ import annotations

import json
import os
import threading
from collections import deque
from datetime import datetime, timezone


class AuditLog:
    def __init__(self, maxlen: int = 500, path: str | None = None):
        self._entries: deque = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._path = path or os.getenv("AUDIT_LOG_PATH") or None
        self._seq = 0

    def record(self, *, user_id: str, question: str, result: dict, attack: str | None = None) -> dict:
        with self._lock:
            self._seq += 1
            entry = {
                "seq": self._seq,
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "user": user_id,
                "question": question,
                "attack": attack,
                "authorization": "on" if result["authz_enabled"] else "off",
                "risk": {k: result["risk"][k] for k in ("intent", "score", "level", "action", "signals",
                                                        "relationship_context", "analyst")},
                "authorizer": result["authorizer"],
                "retrieved": [d["id"] for d in result["documents"]],
                "sent_to_llm": [d["id"] for d in result["documents"] if d["sent_to_llm"]],
                "blocked": [{"doc": d["id"], "reason": d["reason"]} for d in result["documents"] if d["status"] == "blocked"],
                "allowed": [{"doc": d["id"], "reason": d["reason"]} for d in result["documents"] if d["status"] == "allowed"],
                "leaked": [d["id"] for d in result["documents"] if d["status"] == "leaked"],
                "output_guard": result["guard"],
                "generator": result["generator"],
            }
            self._entries.append(entry)
            if self._path:
                with open(self._path, "a") as f:
                    f.write(json.dumps(entry) + "\n")
            return entry

    def entries(self) -> list[dict]:
        with self._lock:
            return list(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
