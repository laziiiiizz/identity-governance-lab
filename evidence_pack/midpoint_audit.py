"""Maps a midPoint audit export to the normalized records the correlator compares with AD changes.

Input is the JSON Lines file scripts/Export-MidpointAudit.ps1 writes: one row per audit event from
the native audit tables (ma_audit_event with its ma_audit_delta and ma_audit_ref rows), each delta as
midPoint's JSON object delta. Only successful EXECUTION-stage MODIFY_OBJECT events on users are read;
each assignment value added or deleted becomes one record. Role and user OIDs become AD SIDs through a
mapping file, because the audit row holds midPoint OIDs, not SIDs. Anything that cannot be mapped is
rejected with a reason, never dropped silently.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

SID = re.compile(r"^S-1-[0-9]+(-[0-9]+){1,14}$")
SOURCE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
# midPoint 4.11.1 writes no such reference for a review; see _review_case
DECISION_REF_NAMES = ("certificationCase", "certificationCampaign", "case")
TAKES_ACCESS_AWAY = ("revoke", "reduce")
# midPoint stamps the case just after the removal (32 ms live)
REMEDY_LIMIT = timedelta(seconds=10)


@dataclass
class Result:
    records: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[dict[str, str]] = field(default_factory=list)
    skipped: int = 0


def _utc(ts: str) -> str:
    t = datetime.fromisoformat(ts)
    if t.tzinfo is None:
        raise ValueError("timestamp has no time zone")
    t = t.astimezone(UTC)
    frac = f".{t.microsecond:06d}".rstrip("0").rstrip(".") if t.microsecond else ""
    return t.strftime("%Y-%m-%dT%H:%M:%S") + frac + "Z"


def _as_list(v: Any) -> list[Any]:
    # midPoint JSON gives a single value as an object and several as a list
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _decision_ref(refs: list[dict[str, Any]], names: tuple[str, ...]) -> str | None:
    for name in names:
        for r in refs:
            if r.get("name") == name and r.get("targetOid"):
                return f"{name}:{r['targetOid']}"
    return None


def _review_case(row: dict[str, Any], user: str, role: str) -> str | None:
    """The one review case behind this removal, or None."""
    if not row.get("taskOid"):
        return None
    removed_at = datetime.fromisoformat(str(row["timestamp"]))
    fitting = [
        f"certificationCase:{case['campaignOid']}/{case['caseId']}"
        for case in _as_list(row.get("reviewCases"))
        if (case.get("userOid"), case.get("roleOid")) == (user, role)
        and str(case.get("outcome") or "").rpartition("#")[2] in TAKES_ACCESS_AWAY
        and case.get("remediedAt")
        and timedelta(0) <= datetime.fromisoformat(case["remediedAt"]) - removed_at <= REMEDY_LIMIT
    ]
    return fitting[0] if len(fitting) == 1 else None


def _delta(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        d = raw
    elif isinstance(raw, str) and raw.lstrip().startswith("{"):
        d = json.loads(raw)
    else:
        raise ValueError("delta is not JSON (XML or binary deltas are not supported)")
    return d.get("objectDelta", d) if isinstance(d.get("objectDelta"), dict) else d


def _changes(delta: dict[str, Any]) -> list[tuple[str, str]]:
    out = []
    for item in _as_list(delta.get("itemDelta")):
        path = str(item.get("path", "")).split(":")[-1].strip("/")
        if path != "assignment":
            continue
        mod = str(item.get("modificationType", "")).lower()
        if mod not in ("add", "delete"):
            raise ValueError(f"assignment {mod or 'unknown'} delta is not supported")
        for value in _as_list(item.get("value")):
            ref = None
            if isinstance(value, dict):
                ref = value.get("c:targetRef") or value.get("targetRef")
            if not isinstance(ref, dict) or not ref.get("oid"):
                raise ValueError("assignment value without targetRef oid")
            if str(ref.get("type", "RoleType")).split(":")[-1] == "RoleType":
                out.append(("add" if mod == "add" else "remove", ref["oid"]))
    return out


def parse(
    rows: list[dict[str, Any]],
    mappings: dict[str, Any],
    decision_ref_names: tuple[str, ...] = DECISION_REF_NAMES,
) -> Result:
    roles: dict[str, str] = mappings.get("roles", {})
    users: dict[str, str] = mappings.get("users", {})
    ignored = set(
        mappings.get("ignored_roles", [])
    )  # roles with no AD group, such as a birthright role
    bad_sids = [s for s in [*roles.values(), *users.values()] if not SID.match(s)]
    if bad_sids:
        raise ValueError(f"mapping holds values that are not SIDs: {bad_sids[:3]}")
    res = Result()
    seen: dict[str, str] = {}
    for n, row in enumerate(rows, 1):
        eid = str(row.get("eventIdentifier") or "")
        where = eid or f"row {n}"
        canon = json.dumps(row, sort_keys=True)
        if eid in seen:
            if seen[eid] != canon:
                res.rejected.append(
                    {"event": where, "reason": "same event identifier with different content"}
                )
            continue  # an identical replayed row is the same event
        seen[eid] = canon
        if (row.get("eventType"), row.get("eventStage"), row.get("outcome")) != (
            "MODIFY_OBJECT",
            "EXECUTION",
            "SUCCESS",
        ):
            res.skipped += 1
            continue
        try:
            if not SOURCE_ID.match(eid):
                raise ValueError("missing or unusable event identifier")
            event_time = _utc(str(row["timestamp"]))
            actor = row.get("initiatorName") or row.get("initiatorOid")
            if not actor:
                raise ValueError("no initiator")
            found = []
            for d in _as_list(row.get("deltas")):
                delta = _delta(d.get("delta"))
                if str(delta.get("objectType", "")).split(":")[-1] != "UserType":
                    continue
                if str(delta.get("changeType", "")).lower() != "modify":
                    continue
                user = delta.get("oid") or d.get("deltaOid")
                for action, role in _changes(delta):
                    if role in ignored:
                        continue
                    if role not in roles:
                        raise ValueError(f"role {role} has no group SID in the mapping")
                    if user not in users:
                        raise ValueError(f"user {user} has no account SID in the mapping")
                    case = _review_case(row, user, role) if action == "remove" else None
                    found.append((action, roles[role], users[user], case or ""))
        except (KeyError, ValueError, TypeError, json.JSONDecodeError) as exc:
            res.rejected.append({"event": where, "reason": str(exc)})
            continue
        if not found:
            res.skipped += 1
            continue
        ref = _decision_ref(_as_list(row.get("refs")), decision_ref_names)
        for i, (action, group, member, case) in enumerate(sorted(set(found))):
            rec: dict[str, Any] = {
                "source_kind": "midpoint",
                "source_id": eid if len(set(found)) == 1 else f"{eid}:{i + 1}",
                "event_time": event_time,
                "action": action,
                "group": group,
                "member": member,
                "actor": str(actor),
            }
            if row.get("channel"):
                rec["channel"] = str(row["channel"])[:256]
            if decision := ref or case:
                rec["decision_ref"] = decision[:256]
            res.records.append(rec)
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--export", required=True, type=Path, help="JSON Lines written by Export-MidpointAudit.ps1"
    )
    ap.add_argument(
        "--mappings",
        required=True,
        type=Path,
        help='{"roles": {oid: group SID}, "users": {oid: account SID}, "ignored_roles": [oid]}',
    )
    ap.add_argument(
        "--out", required=True, type=Path, help="records JSON to write (refused if it exists)"
    )
    ap.add_argument("--from", dest="start", required=True, help="the -From used for the export")
    ap.add_argument("--to", dest="end", required=True, help="the -To used for the export")
    a = ap.parse_args(argv)
    try:
        window = {"from": _utc(a.start), "to": _utc(a.end)}
    except ValueError as exc:
        ap.error(f"--from and --to: {exc}")
    if a.out.exists():
        print(f"{a.out} exists; refusing to overwrite", file=sys.stderr)
        return 2
    rows = [
        json.loads(line)
        for line in a.export.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]
    res = parse(rows, json.loads(a.mappings.read_text(encoding="utf-8-sig")))
    a.out.write_text(
        json.dumps(
            {
                "window": window,
                "records": res.records,
                "rejected": res.rejected,
                "skipped": res.skipped,
            },
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"records {len(res.records)}  rejected {len(res.rejected)}  skipped {res.skipped}")
    return 1 if res.rejected else 0


if __name__ == "__main__":
    sys.exit(main())
