"""Checks AD group changes in Loki against the midPoint audit and alerts on unapproved ones.

  python -m evidence_pack.detect --loki http://127.0.0.1:3100 --alertmanager http://127.0.0.1:9093 \
      --audit audit.json --service-account S-1-5-21-... --clock-offset 3 --state state.json --every 30

A heartbeat line goes to Loki only after a complete run, so a failed run looks like a stopped one.
Record gaps cannot be checked here: the collector stores selected event IDs only.
"""

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from evidence_pack.correlator import ALERTING, Audit, Verdict, correlate, parse_time

ACTIONS = {
    "4728": "add",
    "4732": "add",
    "4756": "add",
    "4729": "remove",
    "4733": "remove",
    "4757": "remove",
}
# Long enough to catch changes the collector delivers late after an outage
LOOKBACK = timedelta(hours=24)
HOLD = timedelta(hours=24)
QUERY_LIMIT = 5000
_SID = re.compile(r"S-1-\d+(-\d+){1,14}")
_DATA = re.compile(r"<Data Name=['\"](\w+)['\"]>([^<]*)</Data>")
SUMMARY = {
    Verdict.UNAUTHORIZED_ACTOR: "{action} of a group member by an account other than midPoint",
    Verdict.UNMATCHED_SERVICE_ACCOUNT: "{action} by the midPoint account with no matching approval",
    Verdict.INCOMPLETE_EVIDENCE: "{action} that could not be checked: the audit evidence is incomplete",
}

Request = Callable[..., Any]


class DetectError(RuntimeError):
    """The run could not be completed, so its silence proves nothing."""


@dataclass(frozen=True, slots=True)
class Config:
    loki: str
    alertmanager: str
    audit: Path
    state: Path
    service_account: str
    clock_offset_s: float
    watch: frozenset[str] = frozenset()
    tenant: str | None = None
    since: datetime | None = None


def request(
    method: str, url: str, body: Any = None, headers: Mapping[str, str] | None = None
) -> Any:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=10) as response:
            raw = response.read()
    except (OSError, urllib.error.URLError) as exc:
        raise DetectError(f"{method} {url.partition('?')[0]}: {exc}") from exc
    return json.loads(raw) if raw else None


def ad_record(host: str, line: str) -> tuple[dict[str, Any], str]:
    """(normalized record, event id) of one stored Security event; ValueError if a field is bad."""
    event = json.loads(line)
    event_id = str(event["event_id"])
    data = {k: html.unescape(v) for k, v in _DATA.findall(event.get("event_data") or "")}
    sids = [data.get(k, "") for k in ("TargetSid", "MemberSid", "SubjectUserSid")]
    if not all(_SID.fullmatch(sid) for sid in sids):
        raise ValueError("group, member or actor SID missing")
    record_id = int(event["eventRecordID"])
    record = {
        "source_kind": "ad",
        "source_id": f"{host}:{record_id}",
        "event_time": parse_time(event["timeCreated"]).astimezone(UTC).isoformat(),
        "action": ACTIONS[event_id],
        "group": sids[0],
        "member": sids[1],
        "actor": sids[2],
        "host": host,
        "record_id": record_id,
    }
    return record, event_id


def load_audit(path: Path) -> Audit:
    """An export that is missing, broken or does not say what time it covers is unreadable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        window = data["window"]
        return Audit(
            readable=True,
            records=data["records"],
            covers_from=parse_time(window["from"]),
            covers_to=parse_time(window["to"]),
            rejected=len(data["rejected"]),
        )
    except (OSError, ValueError, KeyError, TypeError):
        return Audit(readable=False)


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"used": {}, "alerts": {}, "unsent": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        "used": dict(data["used"]),
        "alerts": dict(data["alerts"]),
        "unsent": list(data.get("unsent", [])),
    }


def save_state(path: Path, state: Mapping[str, Any]) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(temp, path)


def read_changes(cfg: Config, now: datetime, req: Request) -> list[tuple[str, str]]:
    query = f'{{source="windowsevent", event_id=~"{"|".join(ACTIONS)}"}}'
    start = max(now - LOOKBACK, cfg.since) if cfg.since else now - LOOKBACK
    params = {
        "query": query,
        "start": str(int(start.timestamp() * 1e9)),
        "end": str(int(now.timestamp() * 1e9)),
        "limit": str(QUERY_LIMIT),
    }
    url = f"{cfg.loki}/loki/api/v1/query_range?{urllib.parse.urlencode(params)}"
    reply = req("GET", url, headers=_tenant(cfg))
    lines = [
        (stream["stream"]["host"], line)
        for stream in reply["data"]["result"]
        for _, line in stream["values"]
    ]
    if len(lines) >= QUERY_LIMIT:
        raise DetectError(f"Loki returned its limit of {QUERY_LIMIT} lines; some may be missing")
    return lines


def _tenant(cfg: Config) -> dict[str, str]:
    return {"X-Scope-OrgID": cfg.tenant} if cfg.tenant else {}


def _alert(labels: dict[str, str], summary: str, runbook: str, start: str, now: datetime) -> dict:
    return {
        "labels": labels | {"severity": "critical"},
        "annotations": {"summary": summary, "runbook": runbook},
        "startsAt": start,
        "endsAt": (now + HOLD).isoformat(),
    }


def _verdict_alert(record: dict, event_id: str, verdict: Verdict, now: datetime) -> dict:
    labels = {
        "alertname": "UnauthorizedAccessChange",
        "verdict": verdict.value,
        "host": record["host"],
        "event_id": event_id,
        "event_record_id": str(record["record_id"]),
        "target_sid": record["group"],
        "member_sid": record["member"],
    }
    summary = SUMMARY[verdict].format(action=record["action"].capitalize())
    runbook = "runbooks/unauthorized-access-change.md"
    return _alert(labels, summary, runbook, record["event_time"], now)


def _unreadable_alert(host: str, line: str, now: datetime) -> tuple[str, dict]:
    try:
        record_id = str(json.loads(line)["eventRecordID"])
    except (ValueError, KeyError, TypeError):
        record_id = "unknown"
    labels = {
        "alertname": "AccessChangeUnreadable",
        "category": "collection",
        "host": host,
        "event_record_id": record_id,
    }
    summary = "A group change was stored but its fields could not be read"
    alert = _alert(labels, summary, "runbooks/collection-loss.md", now.isoformat(), now)
    return f"{host}:{record_id}|unreadable", alert


def run_once(cfg: Config, now: datetime, req: Request = request) -> dict[str, int]:
    state = load_state(cfg.state)
    used, alerts = state["used"], state["alerts"]
    known, unsent = set(alerts), set(state["unsent"])
    approved = {entry["change"] for entry in used.values()}

    records: dict[str, dict] = {}
    event_ids: dict[str, str] = {}
    out_of_scope = unreadable = 0
    events = []
    for host, line in read_changes(cfg, now, req):
        try:
            record, event_id = ad_record(host, line)
        except (ValueError, KeyError, TypeError):
            key, alert = _unreadable_alert(host, line, now)
            alerts.setdefault(key, alert)
            unreadable += 1
            continue
        if cfg.watch and record["group"] not in cfg.watch:
            out_of_scope += 1
        elif record["source_id"] not in approved:
            events.append(record)
            records[record["source_id"]] = record
            event_ids[record["source_id"]] = event_id

    report = correlate(
        events,
        load_audit(cfg.audit),
        service_account=cfg.service_account,
        clock_offset_s=cfg.clock_offset_s,
        now=now,
        reserved={audit_id: entry["change"] for audit_id, entry in used.items()},
    )
    counts = dict.fromkeys((v.value for v in Verdict), 0)
    for finding in report.findings:
        counts[finding.verdict.value] += 1
        record = records[finding.source_id]
        if finding.audit_id:
            used[finding.audit_id] = {"change": finding.source_id, "at": record["event_time"]}
        current = f"{finding.source_id}|{finding.verdict.value}"
        # A verdict can improve once late evidence arrives; close the alert it replaces
        for key, alert in alerts.items():
            if key.startswith(f"{finding.source_id}|") and key != current:
                alert["endsAt"] = min(alert["endsAt"], now.isoformat())
                unsent.discard(key)
        if finding.verdict in ALERTING:
            alerts.setdefault(
                current,
                _verdict_alert(record, event_ids[finding.source_id], finding.verdict, now),
            )
    unsent |= set(alerts) - known
    # Start the hold at delivery, so an outage can't expire an alert
    for key in unsent:
        alerts[key]["endsAt"] = (now + HOLD).isoformat()
    state["unsent"] = sorted(unsent)
    state["used"] = {k: v for k, v in used.items() if parse_time(v["at"]) > now - 2 * LOOKBACK}
    save_state(cfg.state, state)

    # Alertmanager forgets alerts when it restarts, so every open alert is sent on every run
    if alerts:
        req("POST", f"{cfg.alertmanager}/api/v2/alerts", body=list(alerts.values()))
    state["unsent"] = []
    state["alerts"] = {k: a for k, a in alerts.items() if parse_time(a["endsAt"]) > now}
    save_state(cfg.state, state)

    summary = counts | {
        "out_of_scope": out_of_scope,
        "unreadable": unreadable,
        "open_alerts": len(state["alerts"]),
    }
    beat = {
        "stream": {"source": "correlator", "host": "correlator"},
        "values": [[str(int(now.timestamp() * 1e9)), json.dumps(summary, sort_keys=True)]],
    }
    push = f"{cfg.loki}/loki/api/v1/push"
    req("POST", push, body={"streams": [beat]}, headers=_tenant(cfg))
    return summary


def _sid(value: str) -> str:
    if not _SID.fullmatch(value):
        raise argparse.ArgumentTypeError(f"not a SID: {value!r}")
    return value


def _time(value: str) -> datetime:
    try:
        return parse_time(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a time with a zone: {value!r}") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--loki", required=True)
    parser.add_argument("--alertmanager", required=True)
    parser.add_argument("--audit", type=Path, required=True, help="written by midpoint_audit")
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--service-account", type=_sid, required=True)
    parser.add_argument(
        "--clock-offset", type=float, required=True, help="largest offset measured, seconds"
    )
    parser.add_argument(
        "--watch", type=_sid, action="append", default=[], help="group SID; default is every group"
    )
    parser.add_argument("--tenant", help="Loki tenant, only when multi-tenancy is on")
    parser.add_argument(
        "--since", type=_time, help="ignore changes before this time, such as the first setup"
    )
    parser.add_argument("--every", type=float, help="seconds between runs; omit to run once")
    args = parser.parse_args(argv)
    if args.clock_offset < 0:
        parser.error("--clock-offset cannot be negative")
    cfg = Config(
        loki=args.loki.rstrip("/"),
        alertmanager=args.alertmanager.rstrip("/"),
        audit=args.audit,
        state=args.state,
        service_account=args.service_account,
        clock_offset_s=args.clock_offset,
        watch=frozenset(args.watch),
        tenant=args.tenant,
        since=args.since,
    )
    while True:
        code = 0
        try:
            print(json.dumps(run_once(cfg, datetime.now(UTC))), flush=True)
        except DetectError as exc:
            print(f"run failed: {exc}", file=sys.stderr, flush=True)
            code = 1
        if args.every is None:
            return code
        time.sleep(args.every)


if __name__ == "__main__":
    sys.exit(main())
