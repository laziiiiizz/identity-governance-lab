from evidence_pack.controls import (
    Access,
    Decision,
    Employee,
    completeness_gaps,
    review_exceptions,
    sod_conflicts,
    unrevoked,
)

AP_CLERK = "Accounts Payable Clerk"
APPROVER = "Payments Approver"


def emp(emp_no, status="Active", manager=""):
    return Employee(emp_no=emp_no, status=status, manager_emp_no=manager)


def test_completeness_flags_terminated_user_with_access():
    hr = [emp("E1"), emp("E2", status="Terminated")]
    access = [Access("E1", "Finance"), Access("E2", "Finance")]
    assert completeness_gaps(hr, access) == {
        "terminated_with_access": ["E2"],
        "unknown_identity": [],
    }


def test_completeness_flags_access_for_person_not_in_hr():
    access = [Access("E9", "Finance")]
    assert completeness_gaps([emp("E1")], access)["unknown_identity"] == ["E9"]


def test_completeness_clean_population_has_no_gaps():
    gaps = completeness_gaps([emp("E1")], [Access("E1", "Finance")])
    assert gaps == {"terminated_with_access": [], "unknown_identity": []}


def test_sod_flags_user_holding_both_payment_roles():
    access = [Access("E1", AP_CLERK), Access("E1", APPROVER), Access("E2", AP_CLERK)]
    assert sod_conflicts(access, [(AP_CLERK, APPROVER)]) == [("E1", AP_CLERK, APPROVER)]


def test_sod_ignores_users_with_one_side_only():
    access = [Access("E1", AP_CLERK), Access("E2", APPROVER)]
    assert sod_conflicts(access, [(AP_CLERK, APPROVER)]) == []


def test_review_flags_missing_decision_and_self_review_and_wrong_reviewer():
    hr = [emp("E1", manager="E3"), emp("E2", manager="E3"), emp("E3")]
    access = [Access("E1", "Finance"), Access("E2", "Finance"), Access("E3", "Finance")]
    decisions = [
        Decision("E1", "Finance", reviewer="E3", outcome="keep"),
        Decision("E3", "Finance", reviewer="E3", outcome="keep"),
    ]
    result = review_exceptions(hr, access, decisions)
    assert result["missing_decision"] == [("E2", "Finance")]
    assert result["self_review"] == [("E3", "Finance")]
    assert result["not_manager"] == [("E3", "Finance")]


def test_admin_decision_is_fallback_even_when_manager_exists():
    hr = [emp("E1", manager="E3"), emp("E3")]
    access = [Access("E1", AP_CLERK), Access("E3", APPROVER)]
    decisions = [Decision("E1", AP_CLERK, "administrator", "keep")]
    result = review_exceptions(hr, access, decisions)
    assert result["not_manager"] == []
    assert result["fallback_reviewer"] == [("E1", AP_CLERK)]
    assert result["missing_decision"] == [("E3", APPROVER)]


def test_inactive_reviewer_checks_reviewer_status_even_for_the_named_manager():
    hr = [emp("E1", manager="E2"), emp("E2", status="Terminated", manager="E3"), emp("E3")]
    access = [Access("E1", AP_CLERK), Access("E2", APPROVER)]
    decisions = [
        Decision("E1", AP_CLERK, "E2", "revoke"),
        Decision("E2", APPROVER, "E3", "keep"),
    ]
    result = review_exceptions(hr, access, decisions)
    assert result["inactive_reviewer"] == [("E1", AP_CLERK, "E2")]
    assert result["not_manager"] == []


def test_review_without_exceptions_is_clean():
    hr = [emp("E1", manager="E3"), emp("E3")]
    access = [Access("E1", "Finance")]
    decisions = [Decision("E1", "Finance", reviewer="E3", outcome="revoke")]
    assert review_exceptions(hr, access, decisions) == {
        "missing_decision": [],
        "self_review": [],
        "not_manager": [],
        "fallback_reviewer": [],
        "inactive_reviewer": [],
    }


def test_unrevoked_lists_revoke_decisions_still_present_after_review():
    decisions = [
        Decision("E1", "Finance", reviewer="E3", outcome="revoke"),
        Decision("E2", "Finance", reviewer="E3", outcome="revoke"),
        Decision("E4", "Finance", reviewer="E3", outcome="keep"),
    ]
    after = [Access("E1", "Finance"), Access("E4", "Finance")]
    assert unrevoked(decisions, after) == [("E1", "Finance")]
