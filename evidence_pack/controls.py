"""Access-review control tests an auditor reruns: completeness, SoD, review quality, revocation."""

from collections import defaultdict
from dataclasses import dataclass
from typing import TypedDict


@dataclass(frozen=True)
class Employee:
    emp_no: str
    status: str
    manager_emp_no: str


@dataclass(frozen=True)
class Access:
    emp_no: str
    role: str


@dataclass(frozen=True)
class Decision:
    emp_no: str
    role: str
    reviewer: str
    outcome: str


def completeness_gaps(hr: list[Employee], access: list[Access]) -> dict[str, list[str]]:
    """Identities holding access that HR says should not: leavers and unknown people."""
    status = {e.emp_no: e.status for e in hr}
    holders = sorted({a.emp_no for a in access})
    return {
        "terminated_with_access": [h for h in holders if status.get(h) == "Terminated"],
        "unknown_identity": [h for h in holders if h not in status],
    }


def sod_conflicts(access: list[Access], rules: list[tuple[str, str]]) -> list[tuple[str, str, str]]:
    """Users holding both sides of any toxic role pair."""
    roles = defaultdict(set)
    for a in access:
        roles[a.emp_no].add(a.role)
    return [
        (user, left, right)
        for user in sorted(roles)
        for left, right in rules
        if {left, right} <= roles[user]
    ]


class ReviewExceptions(TypedDict):
    missing_decision: list[tuple[str, str]]
    self_review: list[tuple[str, str]]
    fallback_reviewer: list[tuple[str, str]]
    inactive_reviewer: list[tuple[str, str, str]]
    not_manager: list[tuple[str, str]]


def review_exceptions(
    hr: list[Employee], access: list[Access], decisions: list[Decision]
) -> ReviewExceptions:
    """Classify missing decisions and reviewer exceptions against the supplied HR snapshot."""
    manager = {e.emp_no: e.manager_emp_no for e in hr}
    inactive = {e.emp_no for e in hr if e.status == "Terminated"}
    decided = {(d.emp_no, d.role) for d in decisions}
    return {
        "missing_decision": sorted({(a.emp_no, a.role) for a in access} - decided),
        "self_review": sorted((d.emp_no, d.role) for d in decisions if d.reviewer == d.emp_no),
        "fallback_reviewer": sorted(
            (d.emp_no, d.role) for d in decisions if d.reviewer == "administrator"
        ),
        "inactive_reviewer": sorted(
            (d.emp_no, d.role, d.reviewer) for d in decisions if d.reviewer in inactive
        ),
        "not_manager": sorted(
            (d.emp_no, d.role)
            for d in decisions
            if d.reviewer != "administrator" and d.reviewer != manager.get(d.emp_no)
        ),
    }


def unrevoked(decisions: list[Decision], after: list[Access]) -> list[tuple[str, str]]:
    """Revoke decisions whose access still exists after the review closed."""
    remaining = {(a.emp_no, a.role) for a in after}
    return sorted(
        (d.emp_no, d.role)
        for d in decisions
        if d.outcome == "revoke" and (d.emp_no, d.role) in remaining
    )
