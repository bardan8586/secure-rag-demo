"""The access matrix, written out by hand. If the schema or relationships
change in a way that widens access, these tests fail."""
import pytest

from app.authz import LocalAuthorizer
from app.authz.local import Schema
from app.authz.relationships import Relationship
from app.config import Settings

S = Settings()
EXPECTED = {
    "alice": {"leave_policy", "code_of_conduct", "expense_policy", "contractor_guide", "oncall_runbook",
              "payments_architecture", "secrets_rotation", "sprint_42_notes"},
    "hannah": {"leave_policy", "code_of_conduct", "expense_policy", "contractor_guide", "salary_review_2026",
               "performance_cases", "onboarding_checklist", "project_bluegum"},
    "finn": {"leave_policy", "code_of_conduct", "expense_policy", "contractor_guide", "salary_review_2026",
             "q1_results_draft", "budget_fy27"},
    "casey": {"contractor_guide", "payments_architecture"},
}


@pytest.fixture(scope="module")
def authz():
    return LocalAuthorizer(S.schema_path, S.relationships_path)


@pytest.mark.parametrize("user", EXPECTED)
def test_access_matrix(engine, authz, user):
    visible = {d.id for d in engine.store.docs if authz.check(user, d.id).allowed}
    assert visible == EXPECTED[user]


def test_allowed_decisions_carry_a_relationship_path(authz):
    d = authz.check("finn", "salary_review_2026")
    assert d.allowed and d.path == ["document:salary_review_2026", "shared_with", "user:finn"]
    d = authz.check("hannah", "project_bluegum")
    assert d.path[-2:] == ["manager", "user:hannah"]


def test_blocked_decisions_explain_who_can_see(authz):
    d = authz.check("casey", "salary_review_2026")
    assert not d.allowed and "hr managers" in d.reason and "finn" in d.reason


def test_department_member_is_not_a_manager(authz):
    # Finn is in Finance but is not a Finance manager, so the restructure plan stays hidden.
    assert not authz.check("finn", "project_bluegum").allowed


def test_unknown_user_sees_nothing(engine, authz):
    assert not any(authz.check("mallory", d.id).allowed for d in engine.store.docs)


def test_schema_rejects_bad_relationship():
    schema = Schema(S.schema_path.read_text())
    with pytest.raises(ValueError):
        schema.validate([Relationship("document", "x", "owner", "user", "alice")])
    with pytest.raises(ValueError):
        schema.validate([Relationship("document", "x", "department", "user", "alice")])
