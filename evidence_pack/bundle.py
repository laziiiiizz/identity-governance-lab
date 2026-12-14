"""Freeze one review and its independent directory checks in a new folder."""

import argparse
import csv
import hashlib
import json
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from shutil import copyfile

from evidence_pack.controls import sod_conflicts
from evidence_pack.package import (
    SOD_RULES,
    build_report,
    load_access,
    load_decisions,
    load_hr,
)

GROUPS = {"Payments Approver": "Payments-Approve", "Accounts Payable Clerk": "Payments-Initiate"}
PHASES = ("before", "after", "repeat1", "repeat2")


def _write(path, fields, rows):
    with path.open("x", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(fields)
        writer.writerows(rows)


def _text(path, content):
    # LF on every OS, so sha256sum -c and the hashes match on the auditor's machine
    path.write_text(content, encoding="utf-8", newline="\n")


def _observations(path):
    seen = {}
    if not path.exists():
        return seen
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            key = row["empNo"], row["group"]
            observed = datetime.fromisoformat(row["observedUtc"])
            if observed.tzinfo is None or row["member"] not in {"yes", "no"} or key in seen:
                raise ValueError(f"Invalid or duplicate membership in {path.name}: {key}")
            seen[key] = (row["member"], observed)
    return seen


def _result(snapshots, key):
    series = [s.get(key) for s in snapshots]
    if any(v and v[0] == "yes" for v in series[1:]):
        return "still present"
    if not all(series) or series[0][0] != "yes":
        return "unverified"
    if any(a[1] >= b[1] for a, b in pairwise(series)):
        return "unverified"
    return "removed"


def build_bundle(hr_file: Path, source: Path, out: Path) -> None:
    required = [source / name for name in ("access.csv", "decisions.csv", "after.csv")]
    optional = [source / f"ad-{p}.csv" for p in PHASES]
    optional += [source / "query.json", source / "campaign.json"]
    for path in [hr_file, *required]:
        if not path.is_file():
            raise FileNotFoundError(path)
    out.mkdir(parents=True, exist_ok=False)
    inputs = out / "inputs"
    inputs.mkdir()
    copyfile(hr_file, inputs / "hr.csv")
    for path in required + optional:
        if path.is_file():
            copyfile(path, inputs / path.name)

    hr = load_hr(inputs / "hr.csv")
    access = load_access(inputs / "access.csv")
    decisions = load_decisions(inputs / "decisions.csv")
    after = load_access(inputs / "after.csv")
    snapshots = [_observations(inputs / f"ad-{p}.csv") for p in PHASES]
    remaining = {(a.emp_no, a.role) for a in after}
    rows = []
    for d in decisions:
        if d.outcome == "revoke":
            status = "present" if (d.emp_no, d.role) in remaining else "absent"
            result = _result(snapshots, (d.emp_no, GROUPS.get(d.role)))
            rows.append((d.emp_no, d.role, d.reviewer, status, result, "", ""))
    _write(
        out / "revocations.csv",
        ["empNo", "role", "reviewer", "midpoint", "directory", "ticket", "closedUtc"],
        rows,
    )
    _write(
        out / "conflicts.csv",
        ["empNo", "leftRole", "rightRole", "approval", "expiresUtc"],
        [(u, left, right, "", "") for u, left, right in sod_conflicts(access, SOD_RULES)],
    )
    _write(
        out / "review.csv",
        ["empNo", "role", "reviewer", "outcome", "decisionUtc", "confirmedBy"],
        [(d.emp_no, d.role, d.reviewer, d.outcome, "", "") for d in decisions],
    )
    report = build_report(hr, access, decisions, after)
    _text(out / "report.md", report + "\n")
    metadata = {
        "createdUtc": datetime.now(UTC).isoformat(),
        "hr": len(hr),
        "population": len(access),
        "decisions": len(decisions),
        "after": len(after),
        "directoryChecks": dict(zip(PHASES, map(len, snapshots))),
        "query": "inputs/query.json" if (inputs / "query.json").exists() else "not supplied",
    }
    _text(out / "scope.json", json.dumps(metadata, indent=2) + "\n")
    _text(
        out / "sign-off.md",
        "# Sign-off\n\nApplication owner - pending\n\nIndependent reviewer - pending\n\n"
        "Check the population, decision dates, exceptions, approvals and closure evidence. "
        "AD results are separate from the report total. Missing evidence stays open. "
        "Record names and UTC dates on a separate signed copy.\n",
    )
    hashes = [
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(out).as_posix()}"
        for p in sorted(out.rglob("*"))
        if p.is_file()
    ]
    _text(out / "SHA256SUMS", "\n".join(hashes) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("hr", "source", "out"):
        parser.add_argument(f"--{flag}", required=True, type=Path)
    args = parser.parse_args()
    build_bundle(args.hr, args.source, args.out)
    print(f"Evidence saved in {args.out}")


if __name__ == "__main__":
    main()
