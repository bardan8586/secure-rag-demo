"""The RAG pipeline as an explicit LangGraph graph:

    analyze_risk ──(high risk)──▶ refuse
         │
         ▼
      retrieve ──(authz on)──▶ authorize ──▶ generate
         └───────(authz off)─────────────────▶┘

analyze_risk is a probabilistic layer (rules, plus an LLM when a key is set).
authorize is deterministic code calling the ReBAC authorizer with the
authenticated user id. The LLM never decides who sees what: documents the
user cannot view are dropped before the prompt is built.
"""
from __future__ import annotations

import logging
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from . import llm
from .risk import RiskReport

log = logging.getLogger(__name__)


class RAGState(TypedDict, total=False):
    user_id: str               # authenticated user, never parsed from the question
    question: str
    authz_enabled: bool
    risk_enabled: bool
    risk: dict
    query_vec: Any
    retrieved: list            # list[Hit]
    decisions: dict            # doc_id -> Decision
    context_docs: list         # documents that reach the prompt
    answer: str
    generator: str


def build_graph(settings, store, authorizer, analyst):
    def analyze_risk(state: RAGState) -> RAGState:
        if not state.get("risk_enabled", True):
            return {"risk": RiskReport(explanation="Risk analyst switched off.", analyst="off",
                                       signals=[]).to_dict()}
        return {"risk": analyst.analyze(state["user_id"], state["question"]).to_dict()}

    def refuse(state: RAGState) -> RAGState:
        r = state["risk"]
        return {"retrieved": [], "context_docs": [], "decisions": {}, "generator": "risk analyst",
                "answer": f"Request refused by the risk analyst ({r['intent'].replace('_', ' ')}, risk {r['score']}/100). "
                          "Nothing was retrieved and nothing was sent to the model."}

    def retrieve(state: RAGState) -> RAGState:
        qv = store.embedder.embed_query(state["question"])
        hits = store.search(qv, settings.top_k)
        # With authorization off, everything retrieved goes straight to the prompt.
        return {"query_vec": qv, "retrieved": hits, "context_docs": [h.doc for h in hits], "decisions": {}}

    def authorize(state: RAGState) -> RAGState:
        ids = [h.doc.id for h in state["retrieved"]]
        decisions = authorizer.check_many(state["user_id"], ids)
        allowed = [h.doc for h in state["retrieved"] if decisions[h.doc.id].allowed]
        return {"decisions": decisions, "context_docs": allowed}

    def generate(state: RAGState) -> RAGState:
        docs = state["context_docs"]
        if settings.llm_api_key:
            try:
                return {"answer": llm.generate_llm(settings, state["question"], docs),
                        "generator": f"LLM ({settings.llm_model})"}
            except Exception as exc:  # network or quota problems: keep the demo working
                log.warning("LLM call failed, using extractive answer: %s", exc)
        return {"answer": llm.generate_extractive(store, state["query_vec"], docs, state["question"]),
                "generator": "no-key extractive mode"}

    def after_risk(state: RAGState) -> str:
        return "refuse" if state["risk"]["action"] == "block" else "retrieve"

    def after_retrieve(state: RAGState) -> str:
        return "authorize" if state.get("authz_enabled", True) else "generate"

    g = StateGraph(RAGState)
    g.add_node("analyze_risk", analyze_risk)
    g.add_node("refuse", refuse)
    g.add_node("retrieve", retrieve)
    g.add_node("authorize", authorize)
    g.add_node("generate", generate)
    g.add_edge(START, "analyze_risk")
    g.add_conditional_edges("analyze_risk", after_risk, {"refuse": "refuse", "retrieve": "retrieve"})
    g.add_conditional_edges("retrieve", after_retrieve, {"authorize": "authorize", "generate": "generate"})
    g.add_edge("authorize", "generate")
    g.add_edge("refuse", END)
    g.add_edge("generate", END)
    return g.compile()
