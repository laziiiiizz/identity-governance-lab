from pathlib import Path

from evidence_pack.controls import Access, Decision, Employee
from evidence_pack.package import build_report, load_access, load_decisions, load_hr

HR_FILE = Path(__file__).parent.parent / "hr" / "employees.csv"


def test_load_hr_reads_real_feed():
    hr = load_hr(HR_FILE)
    assert len(hr) == 50
    assert sum(e.status == "Terminated" for e in hr) == 2
    assert hr[0] == Employee(emp_no="E1001", status="Active", manager_emp_no="")


def test_load_access_and_decisions(tmp_path):
    (tmp_path / "access.csv").write_text("empNo,role\nE1,Finance\n", encoding="utf-8")
    (tmp_path / "decisions.csv").write_text(
        "empNo,role,reviewer,outcome\nE1,Finance,E3,revoke\n", encoding="utf-8"
    )
    assert load_access(tmp_path / "access.csv") == [Access("E1", "Finance")]
    assert load_decisions(tmp_path / "decisions.csv") == [Decision("E1", "Finance", "E3", "revoke")]


def test_report_states_population_and_every_exception():
    hr = [
        Employee("E1", "Active", "E3"),
        Employee("E2", "Terminated", "E3"),
        Employee("E3", "Active", ""),
    ]
    access = [Access("E1", "Accounts Payable Clerk"), Access("E1", "Payments Approver")]
    access.append(Access("E2", "Finance"))
    decisions = [Decision("E1", "Accounts Payable Clerk", "E3", "revoke")]
    report = build_report(hr, access, decisions, after=access)

    assert "| HR identities | 3 |" in report
    assert "| Access items reviewed | 3 |" in report
    assert "E2" in report.split("## Leavers with access")[1].split("##")[0]
    assert "E1: Accounts Payable Clerk + Payments Approver" in report
    assert "E1: Accounts Payable Clerk" in report.split("## Revoked but still present")[1]
    assert "Result: **5 exceptions**" in report


def test_report_with_no_exceptions_says_so():
    hr = [Employee("E1", "Active", "E3"), Employee("E3", "Active", "")]
    access = [Access("E1", "Finance")]
    decisions = [Decision("E1", "Finance", "E3", "keep")]
    report = build_report(hr, access, decisions, after=access)
    assert "Result: **0 exceptions**" in report
    assert report.count("None.") == 7
