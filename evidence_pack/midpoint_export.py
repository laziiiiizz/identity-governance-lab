"""Turns midPoint REST exports into the access and decision CSVs the evidence pack reads."""

import argparse
import csv
import json
from pathlib import Path
from typing import Any

from evidence_pack.controls import Access, Decision

# midPoint responses accept/revoke/reduce; reduce still takes access away
_OUTCOMES = {"accept": "keep", "revoke": "revoke", "reduce": "revoke"}


def _as_list(value: Any) -> list[Any]:
    # midPoint JSON writes a one-item list as a bare object
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _search_results(export: dict[str, Any]) -> list[dict[str, Any]]:
    return _as_list(export.get("object", {}).get("object"))


def _names(export: dict[str, Any]) -> dict[str, str]:
    return {o["oid"]: o["name"] for o in _search_results(export)}


def access_from_users(users: dict[str, Any], roles: dict[str, Any]) -> list[Access]:
    role_names = _names(roles)
    return [
        Access(user["name"], role_names[oid])
        for user in _search_results(users)
        for assignment in _as_list(user.get("assignment"))
        if (oid := assignment.get("targetRef", {}).get("oid")) in role_names
    ]


def decisions_from_campaign(
    campaign: dict[str, Any], users: dict[str, Any], roles: dict[str, Any]
) -> list[Decision]:
    user_names, role_names = _names(users), _names(roles)
    decisions = []
    for case in _as_list(campaign["accessCertificationCampaign"].get("case")):
        if case.get("@incomplete"):
            # Silently skipping would report every item as undecided
            raise ValueError("campaign cases missing: fetch it with ?include=case")
        outcome = _OUTCOMES.get(case.get("outcome", "").rpartition("#")[2])
        performers = [
            w["performerRef"]["oid"] for w in _as_list(case.get("workItem")) if "performerRef" in w
        ]
        if outcome is None or not performers:
            continue
        decisions.append(
            Decision(
                user_names[case["objectRef"]["oid"]],
                role_names[case["targetRef"]["oid"]],
                user_names[performers[0]],
                outcome,
            )
        )
    return decisions


def _write(path: Path, header: list[str], rows: list[tuple[str, ...]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--users", type=Path, required=True, help="users/search JSON")
    parser.add_argument("--roles", type=Path, required=True, help="roles/search JSON")
    parser.add_argument("--campaign", type=Path, required=True, help="campaign JSON with cases")
    parser.add_argument(
        "--out", type=Path, required=True, help="folder for access.csv, decisions.csv"
    )
    args = parser.parse_args()

    users, roles, campaign = (
        json.loads(p.read_text(encoding="utf-8")) for p in (args.users, args.roles, args.campaign)
    )
    args.out.mkdir(parents=True, exist_ok=True)
    _write(
        args.out / "access.csv",
        ["empNo", "role"],
        [(a.emp_no, a.role) for a in access_from_users(users, roles)],
    )
    _write(
        args.out / "decisions.csv",
        ["empNo", "role", "reviewer", "outcome"],
        [
            (d.emp_no, d.role, d.reviewer, d.outcome)
            for d in decisions_from_campaign(campaign, users, roles)
        ],
    )


if __name__ == "__main__":
    main()
