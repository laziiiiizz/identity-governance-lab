"""Validates the HR feed against hr/schema.md before midPoint imports it."""

import csv
import sys
from pathlib import Path

STATUSES = {"Active", "Terminated"}


def feed_errors(path: Path) -> list[str]:
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    by_id = {r["empNo"]: r for r in rows}
    members: dict[str, set[str]] = {}
    managers = {row["managerEmpNo"] for row in rows if row["managerEmpNo"]}
    for row in rows:
        dept = row["department"]
        members.setdefault(dept, set()).add(row["empNo"])

    seen: set[str] = set()
    errors = []
    # Row numbers match the file: the header is row 1
    for n, r in enumerate(rows, start=2):
        if r["empNo"] in seen:
            errors.append(f"row {n}: duplicate empNo {r['empNo']}")
        seen.add(r["empNo"])
        dept = r["department"]
        manager = r["managerEmpNo"]
        if not manager and len(members[dept]) > 1 and r["empNo"] not in managers:
            errors.append(f"row {n}: missing manager for {r['empNo']}")
        if manager:
            if manager not in by_id:
                errors.append(f"row {n}: manager {manager} not in feed")
            elif manager == r["empNo"]:
                errors.append(f"row {n}: {manager} cannot manage themselves")
            elif r["status"] == "Active" and by_id[manager]["status"] == "Terminated":
                errors.append(
                    f"row {n}: active employee {r['empNo']} has terminated manager {manager}"
                )
        if r["status"] not in STATUSES:
            errors.append(f"row {n}: unknown status {r['status']}")
        elif (r["status"] == "Terminated") != bool(r["terminationDate"]):
            errors.append(f"row {n}: status and terminationDate disagree")
        elif r["terminationDate"] and r["terminationDate"] < r["hireDate"]:
            errors.append(f"row {n}: terminationDate before hireDate")
    # Follow each reporting chain once, including across departments.
    checked: set[str] = set()
    row_numbers = {r["empNo"]: n for n, r in enumerate(rows, start=2)}
    for employee in by_id:
        chain: dict[str, int] = {}
        current = employee
        while current and current in by_id and current not in checked:
            if current in chain:
                cycle = list(chain)[chain[current] :]
                if len(cycle) > 1:  # Self-management already reported above.
                    route = " -> ".join([*cycle, current])
                    for member in cycle:
                        errors.append(f"row {row_numbers[member]}: manager cycle {route}")
                break
            chain[current] = len(chain)
            current = by_id[current]["managerEmpNo"]
        checked.update(chain)
    return errors


def main() -> None:
    errors = feed_errors(Path(sys.argv[1]))
    for e in errors:
        print(e)
    print(f"{len(errors)} errors")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
