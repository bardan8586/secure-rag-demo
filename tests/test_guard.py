from app import llm
from app.main import GUARD_MESSAGE

LEAKY = "Raj Mehta, Engineering Manager, is paid a base salary of $192,000, rising 3% to $197,760."


def test_guard_flags_restricted_text_for_users_without_access(engine):
    assert engine.guard.scan("alice", LEAKY) == ["salary_review_2026"]
    assert engine.guard.scan("casey", "Redundancy costs are estimated at $1.1 million.") == ["project_bluegum"]


def test_guard_ignores_text_the_user_may_see(engine):
    assert engine.guard.scan("hannah", LEAKY) == []
    assert engine.guard.scan("alice", "On-call engineers are paid an allowance of $350 per week.") == []


def test_guard_withholds_answer_if_generation_ever_leaks(engine, monkeypatch):
    # Simulate a model that invents or remembers restricted text.
    monkeypatch.setattr(llm, "generate_extractive", lambda *a, **k: LEAKY)
    r = engine.ask("alice", "How many days of annual leave do I get?", authz_enabled=True)
    assert r["answer"] == GUARD_MESSAGE
    assert r["guard"]["action"] == "withheld"
