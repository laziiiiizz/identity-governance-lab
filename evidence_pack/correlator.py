"""Decides whether each AD group change was an approved midPoint change.

A change is authorized only when the midPoint service account made it and an unused midPoint audit
record with the same action, group and member, tied to a review decision, lies within the window.
Missing evidence never authorizes.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from itertools import pairwise
from typing import Any

WINDOW_BASE_S = 120
# An audit export that ends before the window closed gets this long to catch up
MAX_AUDIT_LAG = timedelta(minutes=5)

Record = Mapping[str, Any]


class Verdict(StrEnum):
    AUTHORIZED = "AUTHORIZED"
    UNAUTHORIZED_ACTOR = "UNAUTHORIZED_ACTOR"
    UNMATCHED_SERVICE_ACCOUNT = "UNMATCHED_SERVICE_ACCOUNT"
    PENDING = "PENDING"
    INCOMPLETE_EVIDENCE = "INCOMPLETE_EVIDENCE"


ALERTING = frozenset(
    {
        Verdict.UNAUTHORIZED_ACTOR,
        Verdict.UNMATCHED_SERVICE_ACCOUNT,
        Verdict.INCOMPLETE_EVIDENCE,
    }
)


@dataclass(frozen=True, slots=True)
class Audit:
    """midPoint audit records and how far they can be trusted; no range means a complete export."""

    readable: bool
    records: Sequence[Record] = ()
    covers_from: datetime | None = None
    covers_to: datetime | None = None
    rejected: int = 0


@dataclass(frozen=True, slots=True)
class Finding:
    source_id: str
    verdict: Verdict
    audit_id: str | None = None


@dataclass(frozen=True, slots=True)
class Report:
    findings: tuple[Finding, ...]
    gaps: tuple[tuple[str, int, int], ...] = ()
    conflicts: tuple[str, ...] = ()


def parse_time(value: str) -> datetime:
    at = datetime.fromisoformat(value)
    if at.tzinfo is None:
        raise ValueError("timestamp has no time zone")
    return at


def _unique(records: Sequence[Record]) -> tuple[dict[str, Record], set[str]]:
    """Records by id, plus the ids that arrived twice with different content."""
    kept: dict[str, Record] = {}
    conflicts: set[str] = set()
    for record in records:
        if kept.setdefault(record["source_id"], record) != record:
            conflicts.add(record["source_id"])
    return kept, conflicts


def record_gaps(events: Sequence[Record]) -> tuple[tuple[str, int, int], ...]:
    """Missing record ids per host. Only meaningful on a feed that keeps every event."""
    by_host: dict[str, set[int]] = {}
    for event in events:
        by_host.setdefault(event["host"], set()).add(event["record_id"])
    return tuple(
        (host, before + 1, after - 1)
        for host, ids in sorted(by_host.items())
        for before, after in pairwise(sorted(ids))
        if after - before > 1
    )


def correlate(
    events: Sequence[Record],
    audit: Audit,
    *,
    service_account: str,
    clock_offset_s: float,
    now: datetime,
    reserved: Mapping[str, str] | None = None,
) -> Report:
    """One verdict per AD change. `reserved` maps audit ids to the change each already approved."""
    if clock_offset_s < 0:
        raise ValueError("clock_offset_s is an absolute offset and cannot be negative")
    window = timedelta(seconds=WINDOW_BASE_S + clock_offset_s)
    changes, bad_changes = _unique(events)
    approvals, bad_approvals = _unique(audit.records)
    usable = sorted(
        (
            (parse_time(r["event_time"]), r)
            for r in approvals.values()
            if r.get("decision_ref") and r["source_id"] not in bad_approvals
        ),
        key=lambda pair: (pair[0], pair[1]["source_id"]),
    )
    used = dict(reserved or {})

    def match(change: Record, at: datetime) -> str | None:
        # Earliest first: with equal windows this never wastes a record a later change needs
        for approved_at, record in usable:
            same = all(record[k] == change[k] for k in ("action", "group", "member"))
            free = used.get(record["source_id"], change["source_id"]) == change["source_id"]
            if same and free and abs(approved_at - at) <= window:
                return str(record["source_id"])
        return None

    def unmatched(at: datetime) -> Verdict:
        closes = at + window
        covered_to = min(now, audit.covers_to) if audit.covers_to else now
        if covered_to <= closes:
            overdue = now > closes + MAX_AUDIT_LAG
            return Verdict.INCOMPLETE_EVIDENCE if overdue else Verdict.PENDING
        starts_late = audit.covers_from is not None and audit.covers_from > at - window
        if starts_late or audit.rejected or bad_approvals:
            return Verdict.INCOMPLETE_EVIDENCE
        return Verdict.UNMATCHED_SERVICE_ACCOUNT

    findings = []
    ordered = sorted(
        changes.values(), key=lambda c: (parse_time(c["event_time"]), c["host"], c["record_id"])
    )
    for change in ordered:
        source_id, at, audit_id = change["source_id"], parse_time(change["event_time"]), None
        if source_id in bad_changes:
            verdict = Verdict.INCOMPLETE_EVIDENCE
        elif change["actor"] != service_account:
            verdict = Verdict.UNAUTHORIZED_ACTOR
        elif not audit.readable:
            verdict = Verdict.INCOMPLETE_EVIDENCE
        elif audit_id := match(change, at):
            used[audit_id] = source_id
            verdict = Verdict.AUTHORIZED
        else:
            verdict = unmatched(at)
        findings.append(Finding(source_id, verdict, audit_id))
    return Report(
        findings=tuple(findings),
        gaps=record_gaps(tuple(changes.values())),
        conflicts=tuple(sorted(bad_changes | bad_approvals)),
    )
