# Risk and control matrix

Each control states the risk it addresses, how it runs, and how the evidence pack retests it.

| ID | Risk | Control | Type | Runs in | Retest (evidence pack) |
|---|---|---|---|---|---|
| IG-01 | Access is created without an HR record | Accounts are provisioned only from the HR feed | Preventive | midPoint inbound from `hr/employees.csv` | `completeness_gaps`: `unknown_identity` is empty |
| IG-02 | Leavers keep access | `status = Terminated` disables the identity and removes roles | Preventive | midPoint | `completeness_gaps`: `terminated_with_access` is empty |
| IG-03 | One person can both create and approve a payment | Role exclusion: Accounts Payable Clerk and Payments Approver | Preventive | midPoint SoD policy rule | `sod_conflicts` is empty |
| IG-04 | Access no longer needed goes unnoticed | Quarterly certification by each user's manager | Detective | midPoint certification campaign | `review_exceptions`: no missing, self-reviewed or non-manager decisions |
| IG-05 | Revoke decisions are not carried out | Access removed after a revoke decision | Corrective | midPoint remediation | `unrevoked` is empty |
| IG-06 | A bad HR file corrupts identities | Feed checked before import | Preventive | CI on every change | `feed_check`: 0 errors |

## Population completeness and accuracy

An auditor relies on the review only if its population is complete and accurate. The pack therefore compares the access list against the HR feed (IG-01, IG-02) before it judges the decisions (IG-04, IG-05).

## Status

| Control | State | Gap |
|---|---|---|
| IG-01 | HR import creates the 50 identities; re-import adds none | Accounts created outside HR are found by the pack, not blocked |
| IG-02 | `Terminated` disables the identity and drops the birthright role at once; a daily task removes other roles | Up to one day before other roles go |
| IG-03 | Exclusion rule refuses the toxic assignment (HTTP 409) | A role assigned while its exclusion target was missing slipped through; IG-04 caught it |
| IG-04 | Campaign over the two payment roles | Reviewer is `administrator`, not the manager, until the org structure exists |
| IG-05 | Automated remediation removed both revoked roles; `Complete-Review.ps1` fails if any stay | None |
| IG-06 | `feed_check` in CI | None |
