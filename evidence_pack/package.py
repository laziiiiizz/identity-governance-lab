"""Builds the access-review evidence report an auditor receives."""

import argparse
import csv
from pathlib import Path

from evidence_pack.controls import (
    Access,
    Decision,
    Employee,
    completeness_gaps,
    review_exceptions,
    sod_conflicts,
    unrevoked,
)

SOD_RULES = [("Accounts Payable Clerk", "Payments Approver")]


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_hr(path: Path) -> list[Employee]:
    return [Employee(r["empNo"], r["status"], r["managerEmpNo"]) for r in _rows(path)]


def load_access(path: Path) -> list[Access]:
    return [Access(r["empNo"], r["role"]) for r in _rows(path)]


def load_decisions(path: Path) -> list[Decision]:
    return [Decision(r["empNo"], r["role"], r["reviewer"], r["outcome"]) for r in _rows(path)]


def _section(title: str, items: list[str]) -> list[str]:
    return [f"## {title}", *([f"- {i}" for i in items] or ["None."]), ""]


def build_report(
    hr: list[Employee], access: list[Access], decisions: list[Decision], after: list[Access]
) -> str:
    gaps = completeness_gaps(hr, access)
    conflicts = sod_conflicts(access, SOD_RULES)
    review = review_exceptions(hr, access, decisions)
    still_there = unrevoked(decisions, after)

    sections = {
        "Leavers with access": gaps["terminated_with_access"],
        "Access held by unknown identities": gaps["unknown_identity"],
        "Separation-of-duties conflicts": [f"{u}: {a} + {b}" for u, a, b in conflicts],
        "Items with no review decision": [f"{u}: {r}" for u, r in review["missing_decision"]],
        "Self-reviewed items": [f"{u}: {r}" for u, r in review["self_review"]],
        "Items not reviewed by the manager": [f"{u}: {r}" for u, r in review["not_manager"]],
        "Items reviewed by the fallback reviewer": [
            f"{u}: {r}" for u, r in review["fallback_reviewer"]
        ],
        "Items decided by an inactive reviewer": [
            f"{u}: {r} (reviewer {reviewer})" for u, r, reviewer in review["inactive_reviewer"]
        ],
        "Revoked but still present": [f"{u}: {r}" for u, r in still_there],
    }
    total = sum(len(items) for items in sections.values())

    lines = [
        "# Access review evidence",
        "",
        (
            "The HR file is a snapshot at report time. It cannot establish whether a reviewer "
            "was active when the decision was made."
        ),
        "",
        "| Measure | Count |",
        "|---|---|",
        f"| HR identities | {len(hr)} |",
        f"| Access items reviewed | {len(access)} |",
        f"| Decisions recorded | {len(decisions)} |",
        "",
        f"Result: **{total} exception{'s' if total != 1 else ''}**",
        "",
    ]
    for title, items in sections.items():
        lines += _section(title, items)
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hr", type=Path, required=True)
    parser.add_argument("--access", type=Path, required=True, help="access at review start")
    parser.add_argument("--decisions", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True, help="access after review closed")
    args = parser.parse_args()
    print(
        build_report(
            load_hr(args.hr),
            load_access(args.access),
            load_decisions(args.decisions),
            load_access(args.after),
        )
    )


if __name__ == "__main__":
    main()
