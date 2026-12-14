import csv
import hashlib
from pathlib import Path

import pytest

from evidence_pack.bundle import build_bundle

ROOT = Path(__file__).parents[1]
SAMPLE = ROOT / "evidence/sample"


def test_sample_bundle_preserves_inputs_and_leaves_unproven_claims_open(tmp_path):
    out = tmp_path / "sample"
    build_bundle(ROOT / "hr/employees.csv", SAMPLE, out)
    assert (out / "report.md").read_text() == (SAMPLE / "report.md").read_text()
    for line in (out / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ")
        assert hashlib.sha256((out / name).read_bytes()).hexdigest() == digest
    assert (out / "inputs/access.csv").read_bytes() == (SAMPLE / "access.csv").read_bytes()
    assert "E1011,Payments Approver" in (out / "revocations.csv").read_text()
    assert "unverified" in (out / "revocations.csv").read_text()
    assert "E1011" in (out / "conflicts.csv").read_text()
    assert "pending" in (out / "sign-off.md").read_text()
    with pytest.raises(FileExistsError):
        build_bundle(ROOT / "hr/employees.csv", SAMPLE, out)


def test_checksum_file_works_with_sha256sum_on_any_os(tmp_path):
    out = tmp_path / "sample"
    build_bundle(ROOT / "hr/employees.csv", SAMPLE, out)
    for name in ["SHA256SUMS", "report.md", "scope.json", "sign-off.md"]:
        assert b"\r" not in (out / name).read_bytes(), name


def test_restore_after_second_sync_is_not_success(tmp_path):
    sample = tmp_path / "input"
    sample.mkdir()
    for name in ["access.csv", "decisions.csv", "after.csv"]:
        (sample / name).write_bytes((SAMPLE / name).read_bytes())
    out = tmp_path / "bundle"
    (sample / "after.csv").write_text("empNo,role\nE1011,Finance\n")
    for name, held in [("before", "yes"), ("after", "no"), ("repeat1", "no"), ("repeat2", "yes")]:
        (sample / f"ad-{name}.csv").write_text(
            f"empNo,group,member,observedUtc\nE1011,Payments-Approve,{held},2026-12-13T12:00:00Z\n"
        )
    build_bundle(ROOT / "hr/employees.csv", sample, out)
    with (out / "revocations.csv").open() as f:
        row = next(csv.DictReader(f))
    assert row["directory"] == "still present"
    assert row["midpoint"] == "absent"


def _directory_result(tmp_path, checks):
    sample = tmp_path / "input"
    sample.mkdir()
    for name in ["access.csv", "decisions.csv", "after.csv"]:
        (sample / name).write_bytes((SAMPLE / name).read_bytes())
    for name, held, when in checks:
        (sample / f"ad-{name}.csv").write_text(
            f"empNo,group,member,observedUtc\nE1011,Payments-Approve,{held},{when}\n"
        )
    out = tmp_path / "bundle"
    build_bundle(ROOT / "hr/employees.csv", sample, out)
    with (out / "revocations.csv").open() as f:
        return next(r for r in csv.DictReader(f) if r["empNo"] == "E1011")["directory"]


def _checks(before="yes", times=("10", "11", "12", "13")):
    held = [before, "no", "no", "no"]
    names = ["before", "after", "repeat1", "repeat2"]
    return [(n, h, f"2026-12-13T{t}:00:00Z") for n, h, t in zip(names, held, times)]


def test_gone_after_both_reruns_is_removed(tmp_path):
    assert _directory_result(tmp_path, _checks()) == "removed"


def test_out_of_order_checks_are_unverified(tmp_path):
    assert _directory_result(tmp_path, _checks(times=("10", "12", "11", "13"))) == "unverified"


def test_never_held_before_review_is_unverified(tmp_path):
    assert _directory_result(tmp_path, _checks(before="no")) == "unverified"


def test_missing_rerun_check_is_unverified(tmp_path):
    assert _directory_result(tmp_path, _checks()[:3]) == "unverified"
