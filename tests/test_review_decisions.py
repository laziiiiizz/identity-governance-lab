"""Rows copied from a real midPoint 4.11.1 review audit."""

import copy

import pytest

from evidence_pack.midpoint_audit import parse

USER, OTHER_USER = "328234c3-5d75-452d-8dac-31a993fa2e17", "11111111-2222-4333-8444-555555555555"
APPROVER, CLERK = "1fbfcfaf-1df4-4533-a31d-c145942c8c1e", "8589166e-d10b-4dce-82e0-ce8454a27673"
CAMPAIGN = "65bd14f9-04e0-4909-8bfe-a0894f6aacc1"
OUTCOME = "http://midpoint.evolveum.com/xml/ns/public/model/certification/outcome#"
MAPS = {
    "roles": {APPROVER: "S-1-5-21-1-2-3-1202", CLERK: "S-1-5-21-1-2-3-1201"},
    "users": {USER: "S-1-5-21-1-2-3-1104", OTHER_USER: "S-1-5-21-1-2-3-1105"},
}


def removal():
    return {
        "eventIdentifier": "1797270622952-5946-1",
        "timestamp": "2026-12-14T17:50:22.952000Z",
        "eventType": "MODIFY_OBJECT",
        "eventStage": "EXECUTION",
        "outcome": "SUCCESS",
        "initiatorName": "administrator",
        "channel": None,
        "taskOid": "7c3e9a52-1b6d-4c8f-b2e0-4a9d3f5e8c21",
        "refs": [],
        "deltas": [
            {
                "deltaOid": USER,
                "delta": {
                    "objectDelta": {
                        "changeType": "modify",
                        "objectType": "c:UserType",
                        "oid": USER,
                        "itemDelta": [
                            {
                                "modificationType": "delete",
                                "path": "c:assignment",
                                "value": [
                                    {
                                        "@id": 22,
                                        "c:targetRef": {"oid": APPROVER, "type": "c:RoleType"},
                                    }
                                ],
                            }
                        ],
                    }
                },
            }
        ],
        "reviewCases": [
            {
                "campaignOid": CAMPAIGN,
                "caseId": 27,
                "userOid": USER,
                "roleOid": APPROVER,
                "outcome": OUTCOME + "revoke",
                "remediedAt": "2026-12-14T17:50:22.984000Z",
            }
        ],
    }


def only_record(row):
    res = parse([row], MAPS)
    assert res.rejected == []
    assert len(res.records) == 1
    return res.records[0]


def test_a_reviewed_removal_names_its_review_case():
    record = only_record(removal())
    assert (record["action"], record["member"]) == ("remove", MAPS["users"][USER])
    assert record["decision_ref"] == f"certificationCase:{CAMPAIGN}/27"


@pytest.mark.parametrize(
    "case",
    [
        {"outcome": OUTCOME + "accept"},
        {"outcome": None},
        {"userOid": OTHER_USER},
        {"roleOid": CLERK},
        {"remediedAt": None},
        {"remediedAt": "2026-12-14T17:50:22.951000Z"},
        {"remediedAt": "2026-12-14T17:50:32.953000Z"},
    ],
    ids=["kept", "undecided", "other user", "other role", "not remedied", "earlier", "too late"],
)
def test_a_case_that_does_not_fit_approves_nothing(case):
    row = removal()
    row["reviewCases"][0] |= case
    assert "decision_ref" not in only_record(row)


def test_a_removal_outside_a_task_is_not_a_reviewed_one():
    row = removal() | {"taskOid": None, "channel": "channels-3#rest"}
    assert "decision_ref" not in only_record(row)


def test_a_review_case_never_approves_an_addition():
    row = removal()
    row["deltas"][0]["delta"]["objectDelta"]["itemDelta"][0]["modificationType"] = "add"
    record = only_record(row)
    assert record["action"] == "add"
    assert "decision_ref" not in record


def test_only_the_reviewed_role_of_a_double_removal_is_approved():
    row = removal()
    values = row["deltas"][0]["delta"]["objectDelta"]["itemDelta"][0]["value"]
    second = copy.deepcopy(values[0])
    second["c:targetRef"]["oid"] = CLERK
    values.append(second)
    records = parse([row], MAPS).records
    approved = {r["group"] for r in records if "decision_ref" in r}
    assert len(records) == 2
    assert approved == {MAPS["roles"][APPROVER]}


def test_an_export_without_review_cases_still_parses():
    row = removal()
    del row["reviewCases"]
    assert "decision_ref" not in only_record(row)
