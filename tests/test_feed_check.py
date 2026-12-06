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
