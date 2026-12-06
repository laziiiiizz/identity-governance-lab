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
| `managerEmpNo` | `E1003` | Empty for department heads; must exist in the file |
| `status` | `Active` | `Active` or `Terminated` |
| `hireDate` | `2019-02-01` | ISO date |
| `terminationDate` | `2026-11-30` | Set only when `status` is `Terminated` |

Lifecycle events come from file changes: a new row is a joiner, a changed `department` or `title` is a mover, and `status = Terminated` is a leaver.
