# Urgent termination drill

Use this drill with the synthetic lab accounts. The goal is to prove that a departing employee loses access in both systems before the daily cleanup runs.

## Confirm the request

1. Pause both the midPoint HR import and the AD sync. Confirm no run is still in flight and hold scheduled and manual runs.
2. Record the approved employee number, effective time in UTC and current roles and groups. Match the number to one row in the full HR feed and one account in each system. Stop on any mismatch.
3. At the effective time, keep the row in `hr/employees.csv`. Set `status` to `Terminated` and enter the effective date in `terminationDate` as YYYY-MM-DD. Immediately disable that account in midPoint and Active Directory. Verify both accounts show disabled. If either system is unavailable, escalate immediately and keep the case open.
4. In midPoint, remove the employee's assigned business roles and check the resulting assignments. The scheduled cleanup runs daily across **all** disabled users. Avoid triggering it for a single employee.

## Reconcile the HR record

From the Identity Governance repository, check the full file.

```powershell
uv run python -m evidence_pack.feed_check hr/employees.csv
if ($LASTEXITCODE -ne 0) { throw "Correct the HR feed before syncing" }
```

Compare the employee count and changed rows with the approved feed. The validator cannot detect every missing row. A partial file can disable unrelated accounts.

Keep routine runs paused. Run the existing **Import HR feed** task in midPoint and verify it succeeds. Confirm the employee stays disabled and the Employee role is gone.

On DC01, use the same validated file. From the Hybrid Homelab directory, preview the changes against the live directory.

```powershell
$feed = Read-Host "Full path to the validated HR file on DC01"
.\ad\Sync-LabDirectory.ps1 -HrFile $feed -WhatIf
```

Expect a move to `Corp/Disabled` and removal of any remaining managed groups. In [midPoint mode](payment-groups.md), PowerShell must leave both payment groups alone. Reconcile the linked account in midPoint and verify removal directly in AD before resuming either job. Stop if the preview includes another employee, enables an account or grants access. After checking the preview, apply the same file and preview again.

```powershell
.\ad\Sync-LabDirectory.ps1 -HrFile $feed
.\ad\Sync-LabDirectory.ps1 -HrFile $feed -WhatIf
```

## Verify and record

- Confirm the second preview proposes zero changes. Check the disabled account in `Corp/Disabled` and verify payment and Linux admin groups are absent.
- Compare the actual group memberships with the original list. Escalate any remaining access outside the sync's managed groups.
- Check existing sessions separately. Account status alone cannot prove that an open session ended.
- Record the request time, disable times, final verification time, before and after memberships, reviewer and any unresolved access. Keep the case open until both systems and active sessions have been checked.
- Resume both syncs only after both sources use the validated feed and the checks pass. Recheck account status after the first routine runs.
