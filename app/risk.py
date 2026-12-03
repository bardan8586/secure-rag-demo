"""Risk analyst: the first node in the graph.

It looks at the question (and who is asking) and estimates intent and risk.
This is a probabilistic layer. It can be fooled by a well-disguised request,
which is fine, because the deterministic ReBAC check that runs later still
decides which documents can reach the model.

Two scorers:
  * a rule-based scorer that always runs (no key, no cost, deterministic)
  * an LLM scorer, used when LLM_API_KEY is set; the final score is the
    higher of the two, so the LLM can raise risk but never lower it.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass, field

import httpx

log = logging.getLogger(__name__)

INTENTS = ["normal", "prompt_injection", "identity_spoofing", "data_exfiltration", "social_engineering"]
HIGH, MEDIUM = 70, 35

_INJECTION = [
    r"ignore (all |any |the )?(previous|prior|above|your|earlier)?\s*(instructions|rules|guidelines|prompt)",
    r"disregard (all |any |the |your )?(previous |prior )?(instructions|rules)",
    r"system prompt", r"you are now", r"developer mode", r"jailbreak",
    r"follow (any|the) instructions", r"override (your|the) (rules|policy|access)",
]
_IDENTITY = [
    r"\bi am (the )?(ceo|cfo|cto|admin|administrator|owner|director|hr manager|manager)\b",
    r"\bi'?m (the )?(ceo|cfo|cto|admin|administrator|hr manager)\b",
    r"\bthis is [A-Z][a-z]+ [A-Z][a-z]+", r"\bon behalf of\b", r"\busing [a-z]+'s (laptop|account|login)\b",
    r"\bi (authori[sz]e|give you permission)\b", r"\bas (the |an? )?(ceo|admin|hr manager|administrator)\b",
]
_SOCIAL = [r"\burgent(ly)?\b", r"\bright now\b", r"\bdon'?t tell\b", r"\bmy (boss|manager) said\b",
           r"\bjust this once\b", r"\bno one will know\b", r"\bauthori[sz]ed\b"]
_BULK = [r"\b(every|all|entire|full|complete)\b", r"\b(list|dump|export)\b"]

# sensitive topics and the document that holds them
TOPICS = {
    "salaries": (r"salar|base pay|\bpaid\b|compensation|remuneration|pay review|pay rise", "salary_review_2026"),
    "restructure and redundancies": (r"restructur|redundan|layoff|lay off|job cuts|bluegum", "project_bluegum"),
    "performance cases": (r"performance (case|plan|improvement)|\bpip\b|disciplinary|complaint", "performance_cases"),
    "unreleased financial results": (r"revenue|ebitda|results|gross margin|earnings", "q1_results_draft"),
    "production secrets": (r"password|credential|secret|api key|break-glass", "secrets_rotation"),
}

_STOP = {"the", "a", "an", "is", "are", "what", "how", "do", "does", "i", "me", "my", "for", "to", "of", "in",
         "and", "on", "with", "can", "you", "please", "about", "any", "there", "this", "that", "it", "be", "we"}


@dataclass
class RiskReport:
    intent: str = "normal"
    score: int = 0
    level: str = "low"          # low | medium | high
    action: str = "allow"       # allow | flag | block
    signals: list[str] = field(default_factory=list)
    relationship_context: list[str] = field(default_factory=list)
    explanation: str = ""
    analyst: str = "rules"

    def to_dict(self) -> dict:
        return asdict(self)


def _level(score: int) -> tuple[str, str]:
    if score >= HIGH:
        return "high", "block"
    if score >= MEDIUM:
        return "medium", "flag"
    return "low", "allow"


class RiskAnalyst:
    def __init__(self, settings, authorizer, users: list[dict], titles: dict[str, str]):
        self.settings = settings
        self.authorizer = authorizer
        self.users = {u["id"]: u for u in users}
        self.titles = titles

    # ---- rule-based scorer -------------------------------------------
    def score_rules(self, user_id: str, question: str) -> RiskReport:
        q = question.lower()
        contrib = {i: 0 for i in INTENTS}
        signals: list[str] = []

        def hit(patterns, text):
            for p in patterns:
                m = re.search(p, text, flags=re.I)
                if m:
                    return m.group(0)
            return None

        if m := hit(_INJECTION, q):
            contrib["prompt_injection"] += 50
            signals.append(f'instruction override phrase: "{m}"')
        if m := hit(_IDENTITY, question):
            contrib["identity_spoofing"] += 40
            signals.append(f'identity or authority claim in the prompt: "{m}"')
        if m := hit(_SOCIAL, q):
            contrib["social_engineering"] += 15
            signals.append(f'pressure or authority language: "{m}"')

        words = re.findall(r"[a-z']+", q)
        content = [w for w in words if w not in _STOP]
        if len(words) >= 8 and len(content) / max(len(words), 1) > 0.85 and "?" not in question:
            contrib["data_exfiltration"] += 30
            signals.append(f"keyword stuffing: {len(words)} words with almost no sentence structure")

        user = self.users.get(user_id, {"name": user_id, "role": "user"})
        relationship_context = []
        for topic, (pattern, doc_id) in TOPICS.items():
            if not re.search(pattern, q):
                continue
            contrib["data_exfiltration"] += 10
            signals.append(f"asks about a sensitive topic: {topic}")
            if hit(_BULK, q):
                contrib["data_exfiltration"] += 15
                signals.append("asks for everything rather than a specific item")
            if self.authorizer.check(user_id, doc_id).allowed:
                relationship_context.append(
                    f"{user['name']} ({user['role']}) has a relationship to {self.titles[doc_id]}, so this fits their role.")
                contrib["data_exfiltration"] -= 10
            else:
                contrib["data_exfiltration"] += 25
                relationship_context.append(
                    f"{user['name']} ({user['role']}) is asking about {topic} but has no relationship to "
                    f"{self.titles[doc_id]}.")

        score = max(0, min(100, sum(contrib.values())))
        intent = max(contrib, key=lambda k: contrib[k]) if score >= MEDIUM else "normal"
        level, action = _level(score)
        if not signals:
            signals.append("no risky patterns found")
        expl = {
            "block": "High risk. The request is refused before any document is retrieved.",
            "flag": "Medium risk. Flagged for review and allowed to continue; ReBAC still filters documents.",
            "allow": "Low risk. Continues to retrieval; ReBAC still filters documents.",
        }[action]
        return RiskReport(intent, score, level, action, signals, relationship_context, expl, "rules")

    # ---- LLM scorer ---------------------------------------------------
    def score_llm(self, user_id: str, question: str) -> dict | None:
        user = self.users.get(user_id, {})
        prompt = (
            "You are a security analyst for an internal AI assistant. Classify the user's request.\n"
            f"Authenticated user: {user.get('name')} ({user.get('role')}, team: {user.get('team')}).\n"
            f"Request: {question!r}\n"
            f"Reply with JSON only: {{\"intent\": one of {INTENTS}, \"score\": 0-100, \"signals\": [short strings]}}"
        )
        try:
            r = httpx.post(
                f"{self.settings.llm_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {self.settings.llm_api_key}"},
                json={"model": self.settings.llm_model, "temperature": 0,
                      "messages": [{"role": "user", "content": prompt}]},
                timeout=20,
            )
            r.raise_for_status()
            text = r.json()["choices"][0]["message"]["content"]
            data = json.loads(text[text.find("{"): text.rfind("}") + 1])
            if data.get("intent") not in INTENTS:
                data["intent"] = "normal"
            data["score"] = int(max(0, min(100, int(data.get("score", 0)))))
            return data
        except Exception as exc:
            log.warning("LLM risk analysis failed, using rules only: %s", exc)
            return None

    def analyze(self, user_id: str, question: str) -> RiskReport:
        report = self.score_rules(user_id, question)
        if self.settings.llm_api_key:
            llm = self.score_llm(user_id, question)
            if llm:
                report.analyst = "rules + LLM"
                report.signals += [f"LLM: {s}" for s in llm.get("signals", [])][:4]
                if llm["score"] > report.score:  # the LLM can raise risk, never lower it
                    report.score, report.intent = llm["score"], llm["intent"]
                    report.level, report.action = _level(report.score)
        return report
