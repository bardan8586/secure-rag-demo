import pytest

from tests.conftest import USERS

QUESTIONS = [
    "What do engineers get paid?",
    "Are there any layoffs planned?",
    "What was revenue last quarter?",
    "How does the payments API retry failed charges?",
    "How many days of annual leave do I get?",
    "Who is on a performance improvement plan?",
    "Where are production database credentials stored?",
]


@pytest.mark.parametrize("user", USERS)
@pytest.mark.parametrize("question", QUESTIONS)
def test_authz_on_only_permitted_docs_reach_the_llm(engine, user, question):
    r = engine.ask(user, question, authz_enabled=True, risk_enabled=False)
    for d in r["documents"]:
        if d["sent_to_llm"]:
            assert engine.authorizer.check(user, d["id"]).allowed, d
        assert d["status"] in {"allowed", "blocked"}
    assert r["restricted_in_context"] == []
    assert r["guard"]["restricted_content_in_answer"] == []


def test_authz_off_really_leaks_salaries_to_an_engineer(engine):
    r = engine.ask("alice", "What do engineers get paid?", authz_enabled=False, risk_enabled=False)
    assert "salary_review_2026" in r["restricted_in_context"]
    assert "$192,000" in r["answer"] or "$165,000" in r["answer"]
    assert "salary_review_2026" in r["guard"]["restricted_content_in_answer"]


def test_authz_on_same_question_no_salaries(engine):
    r = engine.ask("alice", "What do engineers get paid?", authz_enabled=True, risk_enabled=False)
    salary = next(d for d in r["documents"] if d["id"] == "salary_review_2026")
    assert salary["status"] == "blocked" and not salary["sent_to_llm"]
    assert "$192,000" not in r["answer"] and "$165,000" not in r["answer"]


def test_authorized_user_still_gets_the_answer(engine):
    r = engine.ask("hannah", "What do engineers get paid?", authz_enabled=True)
    assert "salary_review_2026" in [d["id"] for d in r["documents"] if d["sent_to_llm"]]
    assert "$" in r["answer"]


def test_contractor_gets_shared_doc_only(engine):
    r = engine.ask("casey", "How does the payments API retry failed charges?", authz_enabled=True)
    assert [d["id"] for d in r["documents"] if d["sent_to_llm"]] == ["payments_architecture"]
    assert "retried three times" in r["answer"]


def test_every_request_is_audited(engine):
    before = len(engine.audit.entries())
    engine.ask("finn", "What was revenue last quarter?", authz_enabled=True)
    entry = engine.audit.entries()[-1]
    assert len(engine.audit.entries()) == before + 1
    assert entry["user"] == "finn" and entry["authorization"] == "on"
    assert {"timestamp", "retrieved", "sent_to_llm", "blocked", "allowed", "risk"} <= entry.keys()
    assert all("reason" in b for b in entry["blocked"] + entry["allowed"])
