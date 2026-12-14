# HR feed schema

`employees.csv` is the authoritative source: midPoint creates, changes and disables identities from it. All people are fictional and every address uses `example.com`.

| Column | Example | Rule |
|---|---|---|
| `empNo` | `E1001` | Unique, never reused; midPoint correlates on it |
| `givenName` | `Ava` | Required |
| `familyName` | `Garcia` | Required |
| `email` | `ava.garcia@example.com` | Unique |
| `department` | `Finance` | Drives birthright roles |
| `title` | `Accounts Payable Clerk` | Drives business roles |
| `managerEmpNo` | `E1003` | Required except for the department head. Reference another employee in this file. Reporting chains must be acyclic. Active employees may only report to active managers. |
| `status` | `Active` | `Active` or `Terminated` |
| `hireDate` | `2019-02-01` | ISO date |
| `terminationDate` | `2026-11-30` | Set only when `status` is `Terminated` |

Lifecycle events come from file changes: a new row is a joiner, a changed `department` or `title` is a mover, and `status = Terminated` is a leaver.

The sample has one head per department. A blank manager is valid for a sole department member or someone named as a manager anywhere in the feed, including by staff in another department. This check does not enforce a particular number of heads. The validator reports every row in a reporting cycle. Controllers, Desk Heads and Operations Managers can report to another employee despite their titles.

The starting heads are Finance E1003, Operations E1005, IT E1006, HR E1008 and Trading E1010.
