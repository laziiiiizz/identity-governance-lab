"""Validates the HR feed against hr/schema.md before midPoint imports it."""

import csv
import sys
from pathlib import Path

STATUSES = {"Active", "Terminated"}


def feed_errors(path: Path) -> list[str]:
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    known = {r["empNo"] for r in rows}
    seen: set[str] = set()
    errors = []
    # Row numbers match the file: the header is row 1
    for n, r in enumerate(rows, start=2):
        if r["empNo"] in seen:
            errors.append(f"row {n}: duplicate empNo {r['empNo']}")
        seen.add(r["empNo"])
        if r["managerEmpNo"] and r["managerEmpNo"] not in known:
            errors.append(f"row {n}: manager {r['managerEmpNo']} not in feed")
        if r["status"] not in STATUSES:
            errors.append(f"row {n}: unknown status {r['status']}")
        elif (r["status"] == "Terminated") != bool(r["terminationDate"]):
            errors.append(f"row {n}: status and terminationDate disagree")
        elif r["terminationDate"] and r["terminationDate"] < r["hireDate"]:
            errors.append(f"row {n}: terminationDate before hireDate")
    return errors


def main() -> None:
    errors = feed_errors(Path(sys.argv[1]))
    for e in errors:
        print(e)
    print(f"{len(errors)} errors")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
