# Identity Governance Lab

Can a former employee still approve payments? This lab uses midPoint to manage payment roles and a Python report to check whether access was removed after a review.

## Status
Working in midPoint 4.11.1 (Docker), with a live Active Directory run on Azure:
- HR file imported as the authoritative source: 50 identities, leavers disabled, re-import creates no duplicates.
- Birthright role `Employee` for every active HR person (48 of 48); disabling a person removes it at once.
- Separation-of-duties rule: adding Payments Approver to an Accounts Payable Clerk is refused with HTTP 409.
- Team managers review the two payment roles. Self-review is disabled. If no eligible team manager is found, the item goes to `administrator`.
- In the isolated manager test, E1003 kept E1011's clerk role and revoked E1012's approver role. Remediation removed the latter in midPoint. E1005 had no manager, so the administrator received that item and left it undecided.

The Hybrid Homelab reads the same HR file through a separate PowerShell sync. The default setup does not send review decisions to Active Directory. The [payment group handoff](docs/runbooks/payment-groups.md) covers the optional AD connector and directory sync setting. Check both systems during an [urgent termination](docs/runbooks/urgent-termination.md).

**Proven live on Azure (2026-12-14).** By default the directory sync gives payment groups by HR title, so a revoked approver who keeps the title gets the group back on the next run. With midPoint owning the two payment groups over LDAPS:
- The 10 title-based memberships were loaded into midPoint first, so linking AD changed nothing except one midPoint-only grant (E1005).
- E1003 reviewed 10 items in the UI: 9 kept, E1012's approver role revoked. Remediation removed E1012 from `Payments-Approve` in AD.
- Two full cycles of HR sync, HR import, recompute and AD reconcile left E1012 out and E1011 in, although HR still lists E1012 as Payments Approver. Department and Linux admin groups did not change.

The [AD proof bundle](evidence/ad-proof/) holds the inputs, four timed AD membership checks and `SHA256SUMS`. Its revocation list marks E1012 `removed`, and its report shows one exception: E1005's administrator item, left undecided on purpose. The lab was torn down after the run.

```mermaid
flowchart LR
    hr[HR file] --> imp[midPoint import] --> roles[Payment roles]
    roles --> review[Manager review] --> rem[Remediation]
    rem -->|LDAPS| ad[(Active Directory)]
    hr --> sync[Directory sync] -->|accounts, departments<br/>payment groups left alone| ad
    roles --> pack[Evidence bundle]
    ad -->|membership checks<br/>before, after, 2 repeats| pack
```

## How I know it works

- **131 tests**, including a check that every committed evidence bundle still matches its `SHA256SUMS`.
- **Separation of duties.** The loader tries to give an Accounts Payable Clerk the approver role and fails unless midPoint refuses it with HTTP 409.
- **Review routing.** Config tests require that reviews go to the team manager, never to the holder, and to the administrator only when no manager is found.
- **The revoke reaches AD and stays gone.** The live run above, with the timed membership checks in the [AD proof bundle](evidence/ad-proof/).
- **No false "removed".** The bundle marks a revoke removed only when four AD checks in time order show it held, gone, and still gone twice. Tests cover out-of-order, missing and never-held cases.
- **Not yet re-runnable.** The midPoint results under Status (48 of 48, the 409 refusal, no duplicates on re-import) were seen in the live lab, but their raw exports were not kept. Only the AD proof bundle is committed.

## Bugs found along the way

- **Linking AD would have stripped access.** The AD connector removes any payment-group member midPoint has not assigned, and most of the 10 title-based members had no midPoint assignment yet. The runbook now loads the existing access first and lets the review decide.
- **The proof bundle could not be verified.** The CSV files are written with CRLF line endings and hashed that way, but git stored them with LF, so `sha256sum -c` failed on every machine. Evidence is now stored byte for byte, and a test checks it.
- **Windows PowerShell hid the refusal.** Its web cmdlets drop the body of midPoint's 409 response, so the loader uses `HttpClient` to read the status.

## How the review works

The HR import creates a team for each manager number. Recomputing users after import lets a manager imported before their reports pick up the manager relation. The team archetype grants Reviewer and End user to managers. In a separate test, changing E1011's manager from E1003 to E1005 moved the next campaign's review to E1005 without changing the employee's payment role.

The report compares decisions to the HR file supplied at report time. A recorded administrator decision counts once as a fallback exception for follow-up. An undecided fallback is a missing decision. A reviewer marked Terminated is flagged separately, even if they are the listed manager. The snapshot cannot establish status at decision time. A decision can trigger several distinct controls.

## Layout
| Folder | Contents |
|---|---|
| `hr/` | Fake HR source file and its schema |
| `midpoint/` | Resources, roles, SoD policies, user template, certification and tasks |
| `scripts/` | Load, complete the review and export, against a running midPoint |
| `evidence_pack/` | Python package that assembles audit evidence |
| `tests/` | pytest suite |
| `docs/` | [Risk and control matrix](docs/rcm.md), [SoD violation runbook](docs/runbooks/sod-violation.md), [Urgent termination](docs/runbooks/urgent-termination.md), [Payment group handoff](docs/runbooks/payment-groups.md) |
| `evidence/sample/` | Sample review inputs and the [report](evidence/sample/report.md) they produce |
| `evidence/ad-proof/` | The live AD run: inputs, four timed membership checks, report and `SHA256SUMS` |

## Sample evidence pack

The sample review has planted problems: a clerk who also approves payments, a revoke that was never carried out, and an item nobody reviewed. The pack finds them, plus both leavers who still hold access:

```powershell
uv run python -m evidence_pack.package --hr hr/employees.csv --access evidence/sample/access.csv `
  --decisions evidence/sample/decisions.csv --after evidence/sample/after.csv
```

Result: **5 exceptions** across leavers, separation of duties, missing decisions and unrevoked access.

To freeze a review for an auditor, build a bundle into a new folder. It copies the inputs, writes the report, revocation and conflict lists, a sign-off page and `SHA256SUMS`:

```powershell
uv run python -m evidence_pack.bundle --hr hr/employees.csv --source evidence/sample --out "evidence/bundles/$(New-Guid)"
```

A revoke counts as removed in AD only when optional `ad-before.csv`, `ad-after.csv`, `ad-repeat1.csv` and `ad-repeat2.csv` checks in the source folder show it held before, gone after, and still gone after two more syncs, in time order. Anything less stays `unverified`.

## midPoint lab

On first setup, copy `.env.example` to `.env` and set both passwords. Run from the project root in a fresh lab. The loader leaves existing campaigns in place, so an old campaign can retain its previous reviewer settings. Use a new output folder for each run.

```powershell
docker compose up -d                                    # midPoint on http://127.0.0.1:8080/midpoint
.\scripts\Load-Midpoint.ps1                             # HR import, roles, SoD check, starts the review
$run = "evidence/live/$(New-Guid)"
.\scripts\Export-Midpoint.ps1 -OutDir "$run/before"
# Record decisions as the assigned reviewers in Certification > My certification items.
.\scripts\Complete-Review.ps1
.\scripts\Export-Midpoint.ps1 -OutDir "$run/after"
uv run python -m evidence_pack.package --hr hr/employees.csv `
  --access "$run/before/access.csv" --decisions "$run/after/decisions.csv" `
  --after "$run/after/access.csv"
```

Each export's own report uses the same access snapshot twice. Use the final command above to compare the original population with the post-remediation assignments. The export reads current direct assignments to the two payment roles. Check the population against the campaign scope, which excludes the administrator as a holder. The sample report uses separate synthetic inputs.

## Checking AD group changes against approvals

The Hybrid Homelab collects the domain controller's group change events in Loki. `evidence_pack.detect` reads them, compares each one with the midPoint audit and sends an alert for a change nobody approved.

| Verdict | Meaning | Alert |
|---|---|---|
| `AUTHORIZED` | midPoint's account made it, and an audit record with a review decision matches action, group, member and time | no |
| `UNAUTHORIZED_ACTOR` | Another account made it, even if an approval exists | yes |
| `UNMATCHED_SERVICE_ACCOUNT` | midPoint's account made it, but no approval matches | yes |
| `PENDING` | The matching window (120 s plus the measured clock offset) is still open | not yet |
| `INCOMPLETE_EVIDENCE` | The audit export is missing, too short or has unreadable rows | yes |

```powershell
.\scripts\Export-MidpointAudit.ps1 -OutFile "$run\audit.jsonl" -From 2026-12-23T00:00:00Z -To 2026-12-23T02:00:00Z
uv run python -m evidence_pack.sid_map --users "$run/users.json" --roles "$run/roles.json" --sids "$run/sids.csv" --out "$run/mappings.json"
uv run python -m evidence_pack.midpoint_audit --export "$run/audit.jsonl" --mappings "$run/mappings.json" `
  --from 2026-12-23T00:00:00Z --to 2026-12-23T02:00:00Z --out "$run/audit.json"
uv run python -m evidence_pack.detect --loki http://127.0.0.1:3100 --alertmanager http://127.0.0.1:9093 `
  --audit "$run/audit.json" --state "$run/state.json" --service-account <SID of midPoint's AD account> --clock-offset 1
```

Make `sids.csv` on the domain controller:

```powershell
@(Get-ADUser -Filter * | Select-Object @{n='Kind';e={'user'}}, @{n='Name';e={$_.SamAccountName}}, SID) +
@(Get-ADGroup -Filter 'Name -like "Payments-*"' | Select-Object @{n='Kind';e={'group'}}, Name, SID) |
    Export-Csv -NoTypeInformation sids.csv
```

Run live on 2026-12-25 against midPoint 4.11.1 and a domain controller on Azure: 0 of 20 unapproved changes missed and 0 false alerts on 21 approved removals ([Homelab evidence](https://github.com/laziiiiizz/hybrid-homelab/tree/main/docs/evidence/detection-drill-2026-12-25)). midPoint's audit row does not name the review, so the export reads the decision from the certification case. The run had no approved additions: a review can only remove access, so an addition made by midPoint raises `UNMATCHED_SERVICE_ACCOUNT`. `--since` skips changes made before the check started, such as the first setup. `--watch` limits the check to named groups; without it every group is checked.

## Run locally

```powershell
uv run pytest
uv run python -m evidence_pack.feed_check hr/employees.csv
```

All people and data in this lab are fake.
