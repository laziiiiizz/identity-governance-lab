# Payment group handoff

Status: run end to end on the Azure lab on 2026-12-14 (proof in [evidence/ad-proof](../../evidence/ad-proof/)). The normal loader leaves this resource alone.

Lessons from that run:
- A self-signed LDAPS certificate is only used by AD DS once it is also in the DC's `LocalMachine\Root` store. Restart NTDS after adding it, then check the served thumbprint.
- Import the same certificate into midPoint's `keystore.jceks` and restart midPoint, or the connection test fails on TLS.
- From a laptop, tunnel LDAPS through the Linux server and bind it to `127.0.0.1` only. Map `dc01.corp.lab` to the Docker host so the certificate name matches.
- Link the group shadows to the roles before importing accounts. Then run [import-ad-accounts.xml](../../midpoint/tasks/import-ad-accounts.xml) and, after each later change, [reconcile-ad-accounts.xml](../../midpoint/tasks/reconcile-ad-accounts.xml).

PowerShell creates accounts and group objects. It manages department and Linux admin memberships. Once switched, midPoint alone controls these two memberships.

| midPoint role | Existing AD group in Corp/Groups |
|---|---|
| Accounts Payable Clerk | Payments-Initiate |
| Payments Approver | Payments-Approve |

## Prepare an isolated lab

1. Use the same 50 fictional employees on both sides. Validate HR first. Keep both syncs paused while changing ownership. Save the current memberships, role assignments and review decisions in a fresh evidence folder.
2. Compare every existing payment membership with the approved midPoint assignments. HR gives payment access by title in the standalone lab. The midPoint loader seeds only a few assignments. The resource is not tolerant, so the first reconcile removes every member midPoint has not assigned. Load the access first: give each current member the matching midPoint role, save that list as the baseline, and let the first review decide what stays. A group outside the review must never be changed.
3. Use the existing private lab connection. Confirm midPoint can resolve DC01 and validate its LDAPS certificate. Keep the directory private. Use a dedicated account with read access and permission to change only the member attribute on the two groups. Start read-only.
4. Import [the optional resource](../../midpoint/resources/ad-ldap.xml) in midPoint. Its defaults are dc01.corp.lab, port 636 and the Corp OU in corp.lab. Check all DNs against the lab. Enter the bind DN and password in midPoint, never in the tracked XML. Test the connection. Stop on errors.
5. Check that the payment entitlement search returns exactly the two groups above. Link each existing group shadow to its corresponding existing role using the table. Verify both role projections. Do this before linking accounts. An absent role link could otherwise look like a revocation.
6. Preview existing account matches by sAMAccountName against the midPoint name. Stop on unmatched or ambiguous accounts. Verify the preview only affects the intended payment memberships. No incoming group assignment mapping should recreate a revoked role.

## Switch both sides

Set `PAYMENT_GROUP_OWNER=MidPoint` in the Hybrid Homelab root `.env` on every host running the sync. Check scheduled jobs and old copies. With no setting the standalone default is HR. Keep the explicit parameter in the job as well. From the Homelab root, preview with the full validated CSV.

```powershell
.\ad\Sync-LabDirectory.ps1 -HrFile $feed -PaymentGroupOwner MidPoint -WhatIf
```

The preview must have no payment AddMember or RemoveMember actions. Check all other changes. Once the comparison is approved, allow the scoped connector writes. Import the existing AD accounts to link them and reconcile the linked users. Review the task results. PowerShell still disables leavers. Remove their payment roles through midPoint and verify AD separately.

## Prove the result

Use a fresh review. Keep each export under a distinct run folder. On DC01 record these direct memberships before review, after remediation and after each of two complete sync cycles.

```powershell
foreach ($group in 'Payments-Initiate','Payments-Approve','GG-Finance','Linux-Admins') {
    $members = @(Get-ADGroupMember -Identity $group -ErrorAction Stop |
        Sort-Object SamAccountName | Select-Object -ExpandProperty SamAccountName)
    [pscustomobject]@{ TimeUtc = [datetime]::UtcNow; Group = $group; Members = $members -join ',' }
}
```

- Verify E1011 holds Payments-Initiate and E1012 holds Payments-Approve before decisions. Confirm the administrator's fallback item separately.
- Have E1003 keep E1011 and revoke E1012. Run remediation, reconcile AD and capture both sides again. E1012 must lose Payments-Approve even though HR still says Payments Approver.
- Run the HR directory sync in MidPoint mode, the HR import, user recompute and AD reconciliation twice. Confirm the revoked group stays absent, the kept group stays present and unrelated memberships match the approved baseline. Do not rerun the seed loader, which assigns the demo roles again.
- If a link breaks or a membership is wrong, pause both jobs. Preserve the evidence and reconcile against the approved roles. Switching back to title-based grants can restore revoked access.

Reference: [midPoint 4.11 associations](https://docs.evolveum.com/midpoint/reference/support-4.11/resources/entitlements/) and the bundled AD native references sample.
