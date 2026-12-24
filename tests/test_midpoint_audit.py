import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from evidence_pack.correlator import Audit, correlate
from evidence_pack.detect import load_audit
from evidence_pack.midpoint_audit import main, parse

F = Path(__file__).parent / "fixtures" / "midpoint_audit"
ROWS = [
    json.loads(line)
    for line in (F / "export-sample.jsonl").read_text(encoding="utf-8").splitlines()
]
MAPS = json.loads((F / "mappings.json").read_text(encoding="utf-8"))
WINDOW = ["--from", "2026-12-23T00:00:00Z", "--to", "2026-12-23T02:00:00Z"]
G_CLERK, G_APPR = "S-1-5-21-1000-2000-3000-1201", "S-1-5-21-1000-2000-3000-1202"
U1, U2 = "S-1-5-21-1000-2000-3000-1104", "S-1-5-21-1000-2000-3000-1105"


@pytest.fixture(scope="module")
def result():
    return parse(ROWS, MAPS)


def by_id(result):
    return {r["source_id"]: r for r in result.records}


def test_assignment_removal_maps_to_a_remove_record(result):
    r = by_id(result)["1766451600000-0-1"]
    assert r == {
        "source_kind": "midpoint",
        "source_id": "1766451600000-0-1",
        "event_time": "2026-12-23T01:00:00Z",
        "action": "remove",
        "group": G_CLERK,
        "member": U1,
        "actor": "svc-midpoint-ad",
        "channel": "http://midpoint.evolveum.com/xml/ns/public/common/channels-3#remediation",
        "decision_ref": "certificationCase:00000000-0000-4000-8000-0000000c0001",
    }


def test_delta_given_as_an_object_and_a_birthright_role_is_ignored(result):
    r = by_id(result)["1766451605000-0-1"]
    assert (r["action"], r["group"], r["event_time"]) == ("add", G_APPR, "2026-12-23T01:00:05.25Z")


def test_two_roles_in_one_event_give_two_records_with_distinct_ids(result):
    ids = by_id(result)
    assert {ids["1766451650000-0-1:1"]["group"], ids["1766451650000-0-1:2"]["group"]} == {
        G_CLERK,
        G_APPR,
    }
    assert "1766451650000-0-1" not in ids


def test_request_stage_failed_and_unrelated_changes_are_skipped(result):
    ids = {r["source_id"].split(":")[0] for r in result.records}
    for eid in ("1766451610000-0-1", "1766451615000-0-1", "1766451640000-0-1"):
        assert eid not in ids
    assert result.skipped == 3


def test_a_change_without_a_review_reference_has_no_decision_ref(result):
    r = by_id(result)["1766451620000-0-1"]
    assert r["actor"] == "administrator" and "decision_ref" not in r


def test_offset_timestamp_is_normalized_to_z(result):
    assert by_id(result)["1766451645000-0-1"]["event_time"] == "2026-12-23T01:00:45Z"


def test_unsupported_and_unmapped_events_are_rejected_with_reasons(result):
    reasons = {x["event"]: x["reason"] for x in result.rejected}
    assert reasons == {
        "1766451625000-0-1": "assignment replace delta is not supported",
        "1766451630000-0-1": "delta is not JSON (XML or binary deltas are not supported)",
        "1766451635000-0-1": "role 00000000-0000-4000-8000-00000000dead has no group SID in the mapping",
    }


def test_identical_replay_gives_one_record(result):
    assert [r["source_id"] for r in result.records].count("1766451600000-0-1") == 1


def test_same_event_id_with_different_content_is_rejected():
    changed = json.loads(json.dumps(ROWS[0]))
    changed["initiatorName"] = "someone-else"
    res = parse([ROWS[0], changed], MAPS)
    assert len(res.records) == 1
    assert res.rejected == [
        {"event": "1766451600000-0-1", "reason": "same event identifier with different content"}
    ]


def test_unknown_user_is_rejected():
    maps = {**MAPS, "users": {}}
    res = parse(ROWS[:1], maps)
    assert res.records == [] and "has no account SID" in res.rejected[0]["reason"]


def test_mapping_values_must_be_sids():
    with pytest.raises(ValueError, match="not SIDs"):
        parse(ROWS, {**MAPS, "roles": {"x": "Payments-Initiate"}})


def test_timestamp_without_zone_is_rejected():
    row = {**ROWS[0], "eventIdentifier": "e-1", "timestamp": "2026-12-23T01:00:00"}
    assert parse([row], MAPS).rejected[0]["reason"] == "timestamp has no time zone"


def test_every_record_matches_the_normalized_record_schema(result):
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((F / "normalized-record.schema.json").read_text(encoding="utf-8"))
    v = jsonschema.Draft202012Validator(schema)
    assert len(result.records) == 6
    for r in result.records:
        assert list(v.iter_errors(r)) == [], r


def test_parsed_records_approve_the_matching_change_and_only_that_one(result):
    approved = by_id(result)["1766451600000-0-1"]
    change = {k: approved[k] for k in ("event_time", "action", "group", "member")}
    change |= {"source_id": "dc01:1", "actor": U2, "host": "dc01", "record_id": 1}
    other = change | {"source_id": "dc01:2", "record_id": 2, "action": "add"}
    report = correlate(
        [change, other],
        Audit(True, result.records),
        service_account=U2,
        clock_offset_s=0,
        now=datetime(2026, 12, 23, 2, tzinfo=UTC),
    )
    assert [f.verdict.value for f in report.findings] == ["AUTHORIZED", "UNMATCHED_SERVICE_ACCOUNT"]


def test_cli_writes_records_and_refuses_to_overwrite(tmp_path):
    out = tmp_path / "records.json"
    code = main(
        [
            "--export",
            str(F / "export-sample.jsonl"),
            "--mappings",
            str(F / "mappings.json"),
            "--out",
            str(out),
            *WINDOW,
        ]
    )
    data = json.loads(out.read_text(encoding="utf-8"))
    assert code == 1  # rejections make the run fail so they are seen
    assert (len(data["records"]), len(data["rejected"]), data["skipped"]) == (6, 3, 3)
    assert (
        main(
            [
                "--export",
                str(F / "export-sample.jsonl"),
                "--mappings",
                str(F / "mappings.json"),
                "--out",
                str(out),
                *WINDOW,
            ]
        )
        == 2
    )


def test_the_output_tells_the_correlator_what_it_covers(tmp_path):
    out = tmp_path / "records.json"
    args = ["--export", str(F / "export-sample.jsonl"), "--mappings", str(F / "mappings.json")]
    main([*args, "--out", str(out), *WINDOW])
    audit = load_audit(out)
    assert (audit.readable, len(audit.records), audit.rejected) == (True, 6, 3)
    assert audit.covers_to == datetime(2026, 12, 23, 2, tzinfo=UTC)


def test_a_window_without_a_time_zone_is_refused(tmp_path):
    args = ["--export", "x", "--mappings", "y", "--out", str(tmp_path / "o.json")]
    with pytest.raises(SystemExit):
        main([*args, "--from", "2026-12-23T00:00:00", "--to", "2026-12-23T02:00:00Z"])


def test_cli_runs_as_a_module(tmp_path):
    root = Path(__file__).resolve().parents[1]
    r = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "evidence_pack.midpoint_audit",
            "--export",
            str(F / "export-sample.jsonl"),
            "--mappings",
            str(F / "mappings.json"),
            "--out",
            str(tmp_path / "o.json"),
            *WINDOW,
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert "records 6  rejected 3  skipped 3" in r.stdout


def test_timestamp_in_another_zone_is_converted_to_utc():
    row = {**ROWS[0], "eventIdentifier": "e-2", "timestamp": "2026-12-23T03:00:00.5+02:00"}
    assert parse([row], MAPS).records[0]["event_time"] == "2026-12-23T01:00:00.5Z"
