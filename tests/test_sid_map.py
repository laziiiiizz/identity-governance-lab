import json
import re
from pathlib import Path

import pytest

from evidence_pack.midpoint_audit import parse
from evidence_pack.sid_map import GROUP_OF_ROLE, IGNORED_ROLES, MappingError, build, main, read_sids

ROOT = Path(__file__).resolve().parents[1]
D = "S-1-5-21-1000000001-2000000002-3000000003"
CLERK, APPROVER = "8589166e-d10b-4dce-82e0-ce8454a27673", "1fbfcfaf-1df4-4533-a31d-c145942c8c1e"


def _export(**names: str) -> dict:
    return {"object": {"object": [{"oid": oid, "name": name} for oid, name in names.items()]}}


ROLES = _export(**{CLERK: "Accounts Payable Clerk", APPROVER: "Payments Approver"})
USERS = _export(u1="E1011", u2="E1012", u3="administrator")
ROWS = [
    {"Kind": "group", "Name": "Payments-Initiate", "SID": f"{D}-1201"},
    {"Kind": "group", "Name": "Payments-Approve", "SID": f"{D}-1202"},
    {"Kind": "user", "Name": "e1011", "SID": f"{D}-1111"},
    {"Kind": "user", "Name": "E1012", "SID": f"{D}-1112"},
]


def test_users_and_roles_get_their_own_sids() -> None:
    mapping, missing = build(USERS, ROLES, read_sids(ROWS))
    assert mapping["roles"] == {CLERK: f"{D}-1201", APPROVER: f"{D}-1202"}
    assert mapping["users"] == {"u1": f"{D}-1111", "u2": f"{D}-1112"}
    assert missing == ["administrator"]


@pytest.mark.parametrize(
    ("rows", "reason"),
    [
        ([*ROWS, ROWS[2]], "twice"),
        ([*ROWS, {"Kind": "user", "Name": "E1013", "SID": f"{D}-1111"}], "share"),
        ([*ROWS, {"Kind": "user", "Name": "E1013", "SID": "S-1-x"}], "unusable"),
        ([*ROWS, {"Kind": "computer", "Name": "DC01$", "SID": f"{D}-1000"}], "unusable"),
        (ROWS[1:], "Payments-Initiate is not in the AD export"),
        (ROWS[:2], "no midPoint user"),
    ],
)
def test_an_unclear_export_is_refused(rows: list[dict[str, str]], reason: str) -> None:
    with pytest.raises(MappingError, match=reason):
        build(USERS, ROLES, read_sids(rows))


def test_a_role_missing_from_the_export_is_refused() -> None:
    with pytest.raises(MappingError, match="Payments Approver"):
        build(USERS, _export(**{CLERK: "Accounts Payable Clerk"}), read_sids(ROWS))


def test_the_table_matches_the_roles_and_the_runbook() -> None:
    files = [p.read_text(encoding="utf-8") for p in (ROOT / "midpoint" / "roles").glob("*.xml")]
    oids = {
        re.search(r"<name>([^<]+)</name>", x)[1]: re.search(r'oid="([^"]+)"', x)[1] for x in files
    }
    assert set(oids) == set(GROUP_OF_ROLE) | set(IGNORED_ROLES.values())
    assert {oid: name for name, oid in oids.items() if name == "Employee"} == IGNORED_ROLES
    runbook = (ROOT / "docs/runbooks/payment-groups.md").read_text(encoding="utf-8")
    assert all(f"| {role} | {group} |" in runbook for role, group in GROUP_OF_ROLE.items())


def test_the_file_feeds_the_audit_parser_and_is_never_overwritten(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "users.json").write_text(json.dumps(USERS), encoding="utf-8")
    (tmp_path / "roles.json").write_text(json.dumps(ROLES), encoding="utf-8")
    lines = ["Kind,Name,SID", *(f'"{r["Kind"]}","{r["Name"]}","{r["SID"]}"' for r in ROWS)]
    # Windows PowerShell writes a byte order mark and CRLF
    (tmp_path / "sids.csv").write_bytes(b"\xef\xbb\xbf" + "\r\n".join(lines).encode())
    args = [f"--{n}={tmp_path / f}" for n, f in
            (("users", "users.json"), ("roles", "roles.json"), ("sids", "sids.csv"), ("out", "m.json"))]  # fmt: skip
    assert main(args) == 0
    assert "administrator" in capsys.readouterr().err

    def event(user: str) -> dict:
        ref = {"targetRef": {"oid": APPROVER, "type": "RoleType"}}
        item = {"path": "assignment", "modificationType": "delete", "value": ref}
        delta = {"objectType": "UserType", "changeType": "modify", "oid": user, "itemDelta": item}
        return {
            "eventIdentifier": f"ev-{user}",
            "eventType": "MODIFY_OBJECT",
            "eventStage": "EXECUTION",
            "outcome": "SUCCESS",
            "timestamp": "2026-12-23T09:00:00Z",
            "initiatorName": "E1003",
            "deltas": [{"delta": delta}],
        }

    mapping = json.loads((tmp_path / "m.json").read_text(encoding="utf-8"))
    out = parse([event("u2"), event("u3")], mapping)
    assert [(r["action"], r["group"], r["member"]) for r in out.records] == [
        ("remove", f"{D}-1202", f"{D}-1112")
    ]
    assert out.rejected == [
        {"event": "ev-u3", "reason": "user u3 has no account SID in the mapping"}
    ]
    assert main(args) == 2
