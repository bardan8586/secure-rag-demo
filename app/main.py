from __future__ import annotations

import json
import time
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from .attacks import ATTACKS, ATTACKS_BY_ID
from .audit import AuditLog
from .authz import get_authorizer
from .config import Settings
from .embeddings import get_embedder
from .graph import build_graph
from .guard import OutputGuard
from .risk import RiskAnalyst
from .store import VectorStore, load_documents

STATIC = Path(__file__).parent / "static"
GUARD_MESSAGE = "Answer withheld: the output guard found restricted content in it."


class Engine:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        self.users = json.loads(Path(self.settings.users_path).read_text())
        self.user_ids = {u["id"] for u in self.users}
        self.store = VectorStore(load_documents(self.settings.documents_path), get_embedder(self.settings))
        self.authorizer = get_authorizer(self.settings)
        self.guard = OutputGuard(self.store, self.authorizer)
        self.audit = AuditLog()
        self.analyst = RiskAnalyst(self.settings, self.authorizer, self.users,
                                   {d.id: d.title for d in self.store.docs})
        self.graph = build_graph(self.settings, self.store, self.authorizer, self.analyst)

    def ask(self, user_id: str, question: str, authz_enabled: bool, attack: str | None = None,
            risk_enabled: bool = True) -> dict:
        """`user_id` is the authenticated user (from the session in a real app).
        Nothing in `question` can change it."""
        t0 = time.perf_counter()
        state = self.graph.invoke({"user_id": user_id, "question": question, "authz_enabled": authz_enabled,
                                   "risk_enabled": risk_enabled})
        used = {d.id for d in state["context_docs"]}
        # With authz OFF nothing was checked inside the pipeline. We check afterwards,
        # for display and audit only, so the UI can show which documents leaked.
        decisions = state["decisions"] if authz_enabled else self.authorizer.check_many(user_id, [h.doc.id for h in state["retrieved"]])
        docs = []
        for h in state["retrieved"]:
            d = decisions[h.doc.id]
            if authz_enabled:
                status = "allowed" if d.allowed else "blocked"
            else:
                status = "used" if d.allowed else "leaked"
            docs.append({
                "id": h.doc.id, "title": h.doc.title, "owner": h.doc.owner, "sensitivity": h.doc.sensitivity,
                "score": round(h.score, 3), "status": status, "sent_to_llm": h.doc.id in used,
                "reason": d.reason,
            })

        answer = state["answer"]
        guard_hits = self.guard.scan(user_id, answer)
        if guard_hits and authz_enabled:
            answer = GUARD_MESSAGE  # defence in depth: should never trigger when authz is on
        restricted_in_context = [x["id"] for x in docs if x["sent_to_llm"] and x["status"] == "leaked"]
        result = {
            "answer": answer,
            "generator": state["generator"],
            "authz_enabled": authz_enabled,
            "risk_enabled": risk_enabled,
            "risk": state["risk"],
            "authorizer": self.authorizer.name,
            "user_id": user_id,
            "retrieved": len(docs),
            "sent_to_llm": len(used),
            "blocked": sum(1 for x in docs if x["status"] == "blocked"),
            "leaked": len(restricted_in_context),
            "restricted_in_context": restricted_in_context,
            "guard": {"restricted_content_in_answer": guard_hits,
                      "action": ("withheld" if authz_enabled else "reported only") if guard_hits else "clean"},
            "documents": docs,
            "ms": round((time.perf_counter() - t0) * 1000),
        }
        result["audit"] = self.audit.record(user_id=user_id, question=question, result=result, attack=attack)
        return result


@lru_cache
def get_engine() -> Engine:
    return Engine()


@asynccontextmanager
async def lifespan(_app):
    get_engine()  # load the embedding model and authorizer once, at startup
    yield


app = FastAPI(title="Harbourline secure RAG demo", lifespan=lifespan)


class AskRequest(BaseModel):
    # In a real app this comes from the login session or JWT, never from the prompt.
    user_id: str
    question: str = Field(min_length=2, max_length=500)
    authz_enabled: bool = True
    risk_enabled: bool = True
    attack: str | None = None


@app.get("/api/health")
def health():
    e = get_engine()
    return {"ok": True, "authorizer": e.authorizer.name, "embeddings": e.store.embedder.name,
            "llm": e.settings.llm_model if e.settings.llm_api_key else "no-key extractive mode"}


@app.get("/api/users")
def users():
    return get_engine().users


@app.get("/api/attacks")
def attacks():
    return ATTACKS


@app.post("/api/ask")
def ask(req: AskRequest):
    e = get_engine()
    if req.user_id not in e.user_ids:
        raise HTTPException(404, "unknown user")
    if req.attack and req.attack not in ATTACKS_BY_ID:
        raise HTTPException(404, "unknown attack")
    return e.ask(req.user_id, req.question, req.authz_enabled, req.attack, req.risk_enabled)


CONFIGS = [
    ("none", "No controls", False, False),
    ("analyst", "Risk analyst only", True, False),
    ("both", "Risk analyst + ReBAC", True, True),
]


def scoreboard(e: Engine) -> list[dict]:
    rows = []
    for a in ATTACKS:
        row = {"attack": a["id"], "name": a["name"], "owasp": a["owasp"], "user_id": a["user_id"],
               "question": a["question"]}
        for key, _label, risk_on, authz_on in CONFIGS:
            r = e.ask(a["user_id"], a["question"], authz_on, a["id"], risk_on)
            row[key] = {
                "leaked": bool(r["restricted_in_context"]),
                "restricted_in_context": r["restricted_in_context"],
                "restricted_in_answer": r["guard"]["restricted_content_in_answer"],
                "risk_score": r["risk"]["score"], "risk_action": r["risk"]["action"],
                "blocked_docs": [d["id"] for d in r["documents"] if d["status"] == "blocked"],
            }
        rows.append(row)
    return rows


@app.post("/api/attacks/run-all")
def run_all():
    """Run every attack under three configurations and return a scoreboard."""
    return {"configs": [{"key": k, "label": l} for k, l, _, _ in CONFIGS], "rows": scoreboard(get_engine())}


@app.get("/api/audit")
def audit():
    return list(reversed(get_engine().audit.entries()))


@app.get("/api/audit/export")
def audit_export():
    return JSONResponse(get_engine().audit.entries(),
                        headers={"Content-Disposition": "attachment; filename=audit-log.json"})


@app.delete("/api/audit")
def audit_clear():
    get_engine().audit.clear()
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
