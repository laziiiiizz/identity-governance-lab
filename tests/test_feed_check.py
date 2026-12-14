from pathlib import Path

from evidence_pack.feed_check import feed_errors

HEADER = "empNo,givenName,familyName,email,department,title,managerEmpNo,status,hireDate,terminationDate\n"
REAL_FEED = Path(__file__).parent.parent / "hr" / "employees.csv"


def write(tmp_path, *rows):
    path = tmp_path / "employees.csv"
    path.write_text(HEADER + "".join(r + "\n" for r in rows), encoding="utf-8")
    return path


def test_real_feed_is_clean():
    assert feed_errors(REAL_FEED) == []


def test_duplicate_employee_number_is_an_error(tmp_path):
    path = write(
        tmp_path,
        "E1,A,B,a@example.com,IT,X,,Active,2020-01-01,",
        "E1,C,D,c@example.com,IT,X,,Active,2020-01-01,",
    )
    assert feed_errors(path) == ["row 3: duplicate empNo E1"]


def test_manager_missing_from_feed_is_an_error(tmp_path):
    path = write(tmp_path, "E1,A,B,a@example.com,IT,X,E9,Active,2020-01-01,")
    assert feed_errors(path) == ["row 2: manager E9 not in feed"]


def test_leaver_without_termination_date_is_an_error(tmp_path):
    path = write(tmp_path, "E1,A,B,a@example.com,IT,X,,Terminated,2020-01-01,")
    assert feed_errors(path) == ["row 2: status and terminationDate disagree"]


def test_unknown_status_is_an_error(tmp_path):
    path = write(tmp_path, "E1,A,B,a@example.com,IT,X,,Retired,2020-01-01,")
    assert feed_errors(path) == ["row 2: unknown status Retired"]


def test_termination_before_hire_is_an_error(tmp_path):
    path = write(tmp_path, "E1,A,B,a@example.com,IT,X,,Terminated,2020-01-01,2019-12-31")
    assert feed_errors(path) == ["row 2: terminationDate before hireDate"]


def test_only_department_head_can_omit_manager(tmp_path):
    path = write(
        tmp_path,
        "E1,A,B,a@example.com,IT,Analyst,E2,Active,2020-01-01,",
        "E2,C,D,c@example.com,IT,Engineer,,Active,2020-01-01,",
        "E3,E,F,e@example.com,IT,Manager,,Active,2020-01-01,",
    )
    assert feed_errors(path) == ["row 4: missing manager for E3"]


def test_department_without_any_manager_is_flagged(tmp_path):
    path = write(
        tmp_path,
        "E1,A,B,a@example.com,IT,Analyst,,Active,2020-01-01,",
        "E2,C,D,c@example.com,IT,Engineer,,Active,2020-01-01,",
    )
    assert feed_errors(path) == ["row 2: missing manager for E1", "row 3: missing manager for E2"]


def test_cross_department_transfer_preserves_both_heads(tmp_path):
    path = write(
        tmp_path,
        "E1003,A,B,a@example.com,Finance,Head,,Active,2020-01-01,",
        "E1005,C,D,c@example.com,Operations,Head,,Active,2020-01-01,",
        "E1011,E,F,e@example.com,Finance,Clerk,E1005,Active,2020-01-01,",
        "E1012,G,H,g@example.com,Finance,Clerk,E1003,Active,2020-01-01,",
        "E1014,I,J,i@example.com,Operations,Analyst,E1003,Active,2020-01-01,",
    )
    assert feed_errors(path) == []


def test_self_manager(tmp_path):
    path = write(tmp_path, "E1,A,B,a@example.com,IT,X,E1,Active,2020-01-01,")
    assert feed_errors(path) == ["row 2: E1 cannot manage themselves"]


def test_manager_cycle_excludes_employee_leading_into_loop(tmp_path):
    path = write(
        tmp_path,
        "E1,A,B,a@example.com,IT,X,E2,Active,2020-01-01,",
        "E2,C,D,c@example.com,IT,X,E3,Active,2020-01-01,",
        "E3,E,F,e@example.com,HR,X,E4,Active,2020-01-01,",
        "E4,G,H,g@example.com,HR,X,E2,Active,2020-01-01,",
    )
    assert feed_errors(path) == [
        "row 3: manager cycle E2 -> E3 -> E4 -> E2",
        "row 4: manager cycle E2 -> E3 -> E4 -> E2",
        "row 5: manager cycle E2 -> E3 -> E4 -> E2",
    ]


def test_two_managers_cannot_report_to_each_other(tmp_path):
    path = write(
        tmp_path,
        "E1,A,B,a@example.com,IT,X,E2,Active,2020-01-01,",
        "E2,C,D,c@example.com,IT,X,E1,Active,2020-01-01,",
    )
    assert feed_errors(path) == [
        "row 2: manager cycle E1 -> E2 -> E1",
        "row 3: manager cycle E1 -> E2 -> E1",
    ]


def test_terminated_manager_only_invalid_for_active_report(tmp_path):
    path = write(
        tmp_path,
        "E1,A,B,a@example.com,IT,X,E2,Active,2020-01-01,",
        "E2,C,D,c@example.com,IT,X,,Terminated,2020-01-01,2025-01-01",
        "E3,E,F,e@example.com,IT,X,E2,Terminated,2020-01-01,2024-01-01",
    )
    assert feed_errors(path) == ["row 2: active employee E1 has terminated manager E2"]
