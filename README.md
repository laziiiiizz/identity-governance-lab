# Identity Governance Lab

How a regulated company controls access: HR data drives joiner, mover and leaver changes in Active Directory through the open-source IGA tool midPoint; separation-of-duties rules block toxic combinations; managers certify access every quarter; and a Python tool builds the evidence pack an auditor asks for.

## Status
In progress. Working today in midPoint 4.11.1 (Docker):
- HR file imported as the authoritative source: 50 identities, leavers disabled, re-import creates no duplicates.
- Birthright role `Employee` for every active HR person (48 of 48); disabling a person removes it at once.
- Separation-of-duties rule: adding Payments Approver to an Accounts Payable Clerk is refused with HTTP 409.
- Access certification campaign over the two payment roles, exported into the evidence pack.
- Revoke decisions removed automatically: 2 revoked, 2 removed, checked by `Complete-Review.ps1`.

Active Directory is added as a target once the homelab domain exists.

## Layout
| Folder | Contents |
|---|---|
| `hr/` | Fake HR source file and its schema |
| `midpoint/` | Resources, roles, SoD policies, user template, certification and tasks |
| `scripts/` | Load, complete the review and export, against a running midPoint |
| `evidence_pack/` | Python package that assembles audit evidence |
| `tests/` | pytest suite |
| `docs/` | [Risk and control matrix](docs/rcm.md), [SoD violation runbook](docs/runbooks/sod-violation.md) |
| `evidence/sample/` | Sample review inputs and the [report](evidence/sample/report.md) they produce |

## Sample evidence pack

The sample review has planted problems: a clerk who also approves payments, a revoke that was never carried out, and an item nobody reviewed. The pack finds them, plus both leavers who still hold access:

```powershell
uv run python -m evidence_pack.package --hr hr/employees.csv --access evidence/sample/access.csv `
  --decisions evidence/sample/decisions.csv --after evidence/sample/after.csv
```

Result: **5 exceptions** across leavers, separation of duties, missing decisions and unrevoked access.

## midPoint lab

Copy `.env.example` to `.env` and set both passwords, then:

```powershell
docker compose up -d                                    # midPoint on http://127.0.0.1:8080/midpoint
.\scripts\Load-Midpoint.ps1                             # HR import, roles, SoD check, starts the review
# record decisions in the midPoint UI: Certification > My certification items
.\scripts\Complete-Review.ps1                           # closes the review, removes revoked access
.\scripts\Export-Midpoint.ps1 -OutDir evidence\live     # campaign + access -> evidence\live\report.md
```

## Run locally

```powershell
uv run pytest
uv run python -m evidence_pack.feed_check hr/employees.csv
```

All people and data in this lab are fake.
