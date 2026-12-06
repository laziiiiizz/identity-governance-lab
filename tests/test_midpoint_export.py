import pytest

from evidence_pack.controls import Access, Decision
from evidence_pack.midpoint_export import access_from_users, decisions_from_campaign

CLERK = "8589166e-d10b-4dce-82e0-ce8454a27673"
APPROVER = "1fbfcfaf-1df4-4533-a31d-c145942c8c1e"
PERSON_ARCHETYPE = "00000000-0000-0000-0000-000000000702"
ADMIN = "00000000-0000-0000-0000-000000000002"
OUTCOME = "http://midpoint.evolveum.com/xml/ns/public/model/certification/outcome#"

ROLES = {
    "object": {
        "object": [
            {"oid": CLERK, "name": "Accounts Payable Clerk"},
            {"oid": APPROVER, "name": "Payments Approver"},
        ]
    }
}

USERS = {
    "object": {
        "object": [
            {
                "oid": "u-1011",
                "name": "E1011",
                "assignment": [
                    {"targetRef": {"oid": PERSON_ARCHETYPE}},
                    {"targetRef": {"oid": CLERK}},
                ],
            },
            # A single assignment comes back as an object, not a one-item list
            {"oid": "u-1012", "name": "E1012", "assignment": {"targetRef": {"oid": APPROVER}}},
            {"oid": "u-1013", "name": "E1013"},
            {"oid": ADMIN, "name": "administrator", "assignment": [{"description": "no target"}]},
        ]
    }
}


def _case(user: str, role: str, outcome: str, performer: str | None = None) -> dict:
    work_item = {"originalAssigneeRef": {"oid": ADMIN}}
    if performer:
        work_item["performerRef"] = {"oid": performer}
    return {
        "objectRef": {"oid": user},
        "targetRef": {"oid": role},
        "outcome": OUTCOME + outcome,
        "workItem": work_item,
    }


def test_access_keeps_only_role_assignments_and_names_them():
    assert access_from_users(USERS, ROLES) == [
        Access("E1011", "Accounts Payable Clerk"),
        Access("E1012", "Payments Approver"),
    ]


def test_decisions_map_accept_to_keep_and_reduce_to_revoke():
    campaign = {
        "accessCertificationCampaign": {
            "case": [
                _case("u-1011", CLERK, "accept", performer=ADMIN),
                _case("u-1012", APPROVER, "reduce", performer=ADMIN),
            ]
        }
    }
    assert decisions_from_campaign(campaign, USERS, ROLES) == [
        Decision("E1011", "Accounts Payable Clerk", "administrator", "keep"),
        Decision("E1012", "Payments Approver", "administrator", "revoke"),
    ]


def test_undecided_cases_are_left_out_so_the_report_flags_them():
    campaign = {
        "accessCertificationCampaign": {
            "case": [
                _case("u-1011", CLERK, "noResponse"),
                _case("u-1012", APPROVER, "notDecided", performer=ADMIN),
            ]
        }
    }
    assert decisions_from_campaign(campaign, USERS, ROLES) == []


def test_outcome_without_a_reviewer_is_not_a_review():
    # outcomeIfNoReviewers fills in an outcome with no human performer
    campaign = {"accessCertificationCampaign": {"case": [_case("u-1011", CLERK, "accept")]}}
    assert decisions_from_campaign(campaign, USERS, ROLES) == []


def test_campaign_fetched_without_cases_is_refused():
    # GET without ?include=case returns a placeholder case with no objectRef
    campaign = {"accessCertificationCampaign": {"case": {"@incomplete": True}}}
    with pytest.raises(ValueError, match="include=case"):
        decisions_from_campaign(campaign, USERS, ROLES)


def test_single_case_object_is_read_like_a_list():
    campaign = {
        "accessCertificationCampaign": {"case": _case(ADMIN, APPROVER, "revoke", performer=ADMIN)}
    }
    assert decisions_from_campaign(campaign, USERS, ROLES) == [
        Decision("administrator", "Payments Approver", "administrator", "revoke"),
    ]
