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

IG-06 and the retest logic run in CI. IG-01 to IG-05 run in midPoint and are not yet configured.
