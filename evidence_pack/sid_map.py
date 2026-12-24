"""Builds the OID to SID mapping midpoint_audit needs from a midPoint export and an AD export.

  python -m evidence_pack.sid_map --users users.json --roles roles.json --sids sids.csv \
      --out mappings.json

sids.csv has the columns Kind,Name,SID (Kind is user or group). An AD account belongs to the
midPoint user with the same name. A user without an account is listed and left out, so a change to
that user is later rejected with a reason instead of being matched to the wrong person.
"""

import argparse
import csv
import json
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from evidence_pack.midpoint_audit import SID
from evidence_pack.midpoint_export import _names

# The role to group table in docs/runbooks/payment-groups.md
GROUP_OF_ROLE = {
    "Accounts Payable Clerk": "Payments-Initiate",
    "Payments Approver": "Payments-Approve",
}
# Birthright role, no AD group behind it
IGNORED_ROLES = {"2e8f4c1a-6b3d-4f7e-9c5a-8d1b0e2f4a6c": "Employee"}


class MappingError(ValueError):
    """The two exports do not give one clear answer."""


def read_sids(rows: Iterable[Mapping[str, str]]) -> dict[str, dict[str, str]]:
    """{kind: {lower-case name: SID}}; AD names ignore case."""
    found: dict[str, dict[str, str]] = {"user": {}, "group": {}}
    owner: dict[str, str] = {}
    for row in rows:
        kind, name, sid = (row.get(k, "").strip() for k in ("Kind", "Name", "SID"))
        if kind not in found or not name or not SID.match(sid):
            raise MappingError(f"unusable row: {kind!r}, {name!r}, {sid!r}")
        if name.lower() in found[kind]:
            raise MappingError(f"{kind} {name} is listed twice")
        if sid in owner:
            raise MappingError(f"{owner[sid]} and {name} share {sid}")
        found[kind][name.lower()] = sid
        owner[sid] = name
    return found


def build(
    users: dict[str, Any], roles: dict[str, Any], sids: Mapping[str, Mapping[str, str]]
) -> tuple[dict[str, Any], list[str]]:
    """(mapping, midPoint users without an AD account)."""
    role_oids = {name: oid for oid, name in _names(roles).items()}
    role_map = {}
    for role, group in GROUP_OF_ROLE.items():
        if role not in role_oids:
            raise MappingError(f"role {role} is not in the midPoint export")
        if group.lower() not in sids["group"]:
            raise MappingError(f"group {group} is not in the AD export")
        role_map[role_oids[role]] = sids["group"][group.lower()]
    user_map, missing = {}, []
    for oid, name in _names(users).items():
        sid = sids["user"].get(name.lower())
        if sid:
            user_map[oid] = sid
        else:
            missing.append(name)
    if not user_map:
        raise MappingError("no midPoint user has an account in the AD export")
    mapping = {"roles": role_map, "users": user_map, "ignored_roles": sorted(IGNORED_ROLES)}
    return mapping, sorted(missing)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--users", type=Path, required=True, help="users/search JSON")
    parser.add_argument("--roles", type=Path, required=True, help="roles/search JSON")
    parser.add_argument("--sids", type=Path, required=True, help="CSV with Kind,Name,SID")
    parser.add_argument("--out", type=Path, required=True, help="refused if it exists")
    args = parser.parse_args(argv)
    if args.out.exists():
        print(f"{args.out} exists; refusing to overwrite", file=sys.stderr)
        return 2
    users, roles = (json.loads(p.read_text(encoding="utf-8-sig")) for p in (args.users, args.roles))
    try:
        with args.sids.open(newline="", encoding="utf-8-sig") as f:
            mapping, missing = build(users, roles, read_sids(csv.DictReader(f)))
    except MappingError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    text = json.dumps(mapping, indent=1, sort_keys=True) + "\n"
    args.out.write_text(text, encoding="utf-8", newline="\n")
    print(f"roles {len(mapping['roles'])}  users {len(mapping['users'])}")
    if missing:
        print(f"no AD account: {', '.join(missing)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
