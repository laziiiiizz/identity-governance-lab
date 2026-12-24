import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from evidence_pack.correlator import Audit, Verdict, correlate, parse_time, record_gaps

CASES = sorted((Path(__file__).parent / "fixtures" / "correlator").glob("*.json"))
SVC = "S-1-5-21-0-0-0-1105"
T0 = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)


def change(record_id: int = 1, at: datetime = T0, **over: object) -> dict:
    base = {
        "source_kind": "ad",
        "source_id": f"dc01:{record_id}",
        "event_time": at.isoformat(),
        "action": "add",
        "group": "S-1-5-21-0-0-0-1201",
        "member": "S-1-5-21-0-0-0-1112",
        "actor": SVC,
        "host": "dc01",
        "record_id": record_id,
    }
    return base | over


def approval(audit_id: str = "a1", at: datetime = T0, **over: object) -> dict:
    base = {
        "source_kind": "midpoint",
        "source_id": audit_id,
        "event_time": at.isoformat(),
        "action": "add",
        "group": "S-1-5-21-0-0-0-1201",
        "member": "S-1-5-21-0-0-0-1112",
        "actor": "administrator",
        "decision_ref": "certificationCase:1",
    }
    return base | over


def verdicts(events: list, audit: Audit, now: datetime = T0 + timedelta(hours=1), **kw) -> list:
    report = correlate(events, audit, service_account=SVC, clock_offset_s=3, now=now, **kw)
    return [f.verdict for f in report.findings]


@pytest.mark.parametrize("path", CASES, ids=lambda p: p.stem)
def test_contract_fixture(path: Path) -> None:
    case = json.loads(path.read_text(encoding="utf-8"))
    audit = case["midpoint_audit"]
    report = correlate(
        case["ad_events"],
        Audit(audit["readable"], audit["records"]),
        service_account=case["service_account"],
        clock_offset_s=case["max_clock_offset_s"],
        now=parse_time(case["evaluated_at"]),
    )
    got = {f.source_id: f.verdict.value for f in report.findings}
    assert len(report.findings) == len(case["expected"]["verdicts"])
    assert got == {v["source_id"]: v["verdict"] for v in case["expected"]["verdicts"]}
    gaps = [{"host": h, "missing_from": a, "missing_to": b} for h, a, b in report.gaps]
    assert gaps == case["expected"]["gaps"]


def test_every_contract_fixture_is_present() -> None:
    assert len(CASES) == 14


def test_an_approval_used_in_an_earlier_run_cannot_approve_another_change() -> None:
    second = [change(2, T0 + timedelta(seconds=30))]
    audit = Audit(True, [approval()])
    assert verdicts(second, audit) == [Verdict.AUTHORIZED]
    assert verdicts(second, audit, reserved={"a1": "dc01:1"}) == [Verdict.UNMATCHED_SERVICE_ACCOUNT]
    assert verdicts(second, audit, reserved={"a1": "dc01:2"}) == [Verdict.AUTHORIZED]


def test_two_changes_use_two_approvals_whatever_order_the_export_has() -> None:
    late = approval("late", T0 + timedelta(seconds=140))
    early = approval("early", T0 + timedelta(seconds=20))
    third = approval("third", T0 + timedelta(seconds=120))
    events = [change(1), change(2, T0 + timedelta(seconds=230))]
    assert verdicts(events, Audit(True, [late, early])) == [Verdict.AUTHORIZED] * 2
    assert verdicts(events, Audit(True, [third, early])) == [Verdict.AUTHORIZED] * 2


@pytest.mark.parametrize("other", [{"member": "S-1-5-21-0-0-0-1"}, {"group": "S-1-5-21-0-0-0-2"}])
def test_an_approval_for_someone_or_something_else_does_not_count(other: dict) -> None:
    audit = Audit(True, [approval(**other)])
    assert verdicts([change()], audit) == [Verdict.UNMATCHED_SERVICE_ACCOUNT]


def test_the_window_must_have_passed_before_a_change_is_unmatched() -> None:
    closes = T0 + timedelta(seconds=123)
    assert verdicts([change()], Audit(True), now=closes) == [Verdict.PENDING]
    after = closes + timedelta(microseconds=1)
    assert verdicts([change()], Audit(True), now=after) == [Verdict.UNMATCHED_SERVICE_ACCOUNT]


def test_one_missing_record_is_a_gap() -> None:
    assert record_gaps([change(1), change(3)]) == (("dc01", 2, 2),)
    assert record_gaps([change(1), change(2)]) == ()


def test_an_export_that_ends_too_early_is_pending_then_incomplete() -> None:
    audit = Audit(True, [], covers_from=T0 - timedelta(hours=1), covers_to=T0)
    closes = T0 + timedelta(seconds=123)
    lag = timedelta(minutes=5)
    assert verdicts([change()], audit, now=closes + lag) == [Verdict.PENDING]
    late = closes + lag + timedelta(seconds=1)
    assert verdicts([change()], audit, now=late) == [Verdict.INCOMPLETE_EVIDENCE]


def test_an_export_that_starts_inside_the_window_proves_nothing() -> None:
    audit = Audit(True, [], covers_from=T0, covers_to=T0 + timedelta(hours=1))
    assert verdicts([change()], audit) == [Verdict.INCOMPLETE_EVIDENCE]


def test_a_rejected_audit_row_might_be_the_missing_approval() -> None:
    assert verdicts([change()], Audit(True, [], rejected=1)) == [Verdict.INCOMPLETE_EVIDENCE]
    assert verdicts([change()], Audit(True, [approval()], rejected=1)) == [Verdict.AUTHORIZED]


def test_one_id_with_two_contents_authorizes_nothing_and_is_reported() -> None:
    other = approval(decision_ref="certificationCase:2")
    audit = Audit(True, [approval(), other])
    report = correlate(
        [change()], audit, service_account=SVC, clock_offset_s=3, now=T0 + timedelta(hours=1)
    )
    assert report.findings[0].verdict is Verdict.INCOMPLETE_EVIDENCE
    assert report.conflicts == ("a1",)


def test_a_changed_ad_record_is_not_trusted() -> None:
    events = [change(), change(member="S-1-5-21-0-0-0-9999")]
    assert verdicts(events, Audit(True, [approval()])) == [Verdict.INCOMPLETE_EVIDENCE]


def test_a_time_without_a_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="time zone"):
        verdicts([change(event_time="2026-12-21T10:00:00")], Audit(True, []))


def test_a_negative_clock_offset_is_refused() -> None:
    with pytest.raises(ValueError, match="negative"):
        correlate([], Audit(True), service_account=SVC, clock_offset_s=-1, now=T0)
