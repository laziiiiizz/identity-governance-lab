# Identity Governance Lab

How a regulated company controls access: HR data drives joiner, mover and leaver changes in Active Directory through the open-source IGA tool midPoint; separation-of-duties rules block toxic combinations; managers certify access every quarter; and a Python tool builds the evidence pack an auditor asks for.

## Status
In progress. midPoint runs in Docker with the HR file as its source; Active Directory is added as a target once the homelab domain exists.

## Layout
| Folder | Contents |
|---|---|
| `hr/` | Fake HR source file and its schema |
| `midpoint/` | Resources, roles, SoD policies and certification definitions |
| `evidence_pack/` | Python package that assembles audit evidence |
| `tests/` | pytest suite |
| `docs/` | Control narrative, risk-control matrix, runbooks |

All people and data in this lab are fake.
