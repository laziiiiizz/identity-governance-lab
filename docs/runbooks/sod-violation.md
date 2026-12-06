# Runbook: separation-of-duties violation (IG-03)

## When this applies
- midPoint refuses an assignment with HTTP 409 and `Violation of SoD policy`.
- The evidence report lists an item under "Separation-of-duties conflicts".

## Refused request (409)
The control worked. Nothing is changed.
1. Tell the requester which pair is exclusive: Accounts Payable Clerk and Payments Approver.
2. If the person must change jobs, remove the old role first, then request the new one.
3. A business exception needs written approval from the finance controller and an end date. Record it before anyone changes the rule.

## Conflict found in the report
The preventive rule was bypassed, so treat it as an incident.
1. Confirm in midPoint: Users > the person > Assignments shows both roles.
2. Find how it happened: the assignment's metadata gives the channel, time and requester.
3. Remove the role that the person's HR title does not need. Use a certification revoke so the removal is recorded.
4. Run `.\scripts\Export-Midpoint.ps1 -OutDir evidence\live` again and check that the conflict is gone.
5. Check payments the person entered and approved during the overlap. Escalate any to the finance controller.

## Seen in this lab
An assignment to the Payments Approver role was stored while that role did not exist yet; midPoint answered "not found" but kept the assignment, and the exclusion was never checked. The certification campaign found it. Load roles before any assignment; `Load-Midpoint.ps1` does this.
