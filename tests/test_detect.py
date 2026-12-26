import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from evidence_pack import detect
from evidence_pack.detect import Config, DetectError, ad_record, load_audit, main, run_once

SVC = "S-1-5-21-0-0-0-1105"
ADMIN = "S-1-5-21-0-0-0-500"
GROUP = "S-1-5-21-0-0-0-1201"
OTHER_GROUP = "S-1-5-21-0-0-0-1300"
MEMBER = "S-1-5-21-0-0-0-1112"
T0 = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
LATER = T0 + timedelta(minutes=10)


def line(record_id: int = 1, actor: str = SVC, group: str = GROUP, event_id: int = 4728) -> str:
    data = {"TargetSid": group, "MemberSid": MEMBER, "SubjectUserSid": actor}
    return json.dumps(
        {
            "event_id": event_id,
            "eventRecordID": record_id,
            "timeCreated": "2026-12-21T10:00:00.1234567Z",
            "event_data": "".join(f"<Data Name='{k}'>{v}</Data>" for k, v in data.items()),
        }
    )


class Lab:
    """Stands in for Loki and Alertmanager and remembers what was sent."""

    def __init__(self, *lines: str) -> None:
        self.lines = list(lines)
        self.posts: list[list[dict]] = []
        self.beats: list[dict] = []
        self.alertmanager_up = True

    def __call__(self, method: str, url: str, body=None, headers=None):
        if "/query_range" in url:
            values = [["0", x] for x in self.lines]
            return {"data": {"result": [{"stream": {"host": "dc01"}, "values": values}]}}
        if url.endswith("/api/v2/alerts"):
            if not self.alertmanager_up:
                raise DetectError("connection refused")
            self.posts.append(json.loads(json.dumps(body)))
            return None
        assert method == "POST" and url.endswith("/loki/api/v1/push")
        self.beats.append(body["streams"][0])
        return None


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    return Config(
        loki="http://loki",
        alertmanager="http://am",
        audit=tmp_path / "audit.json",
        state=tmp_path / "state.json",
        service_account=SVC,
        clock_offset_s=3,
    )


def write_audit(cfg: Config, *records: dict, to: datetime = LATER) -> None:
    window = {"from": (T0 - timedelta(days=2)).isoformat(), "to": to.isoformat()}
    cfg.audit.write_text(json.dumps({"records": records, "rejected": [], "window": window}))


def approval(audit_id: str = "a1") -> dict:
    return {
        "source_id": audit_id,
        "event_time": "2026-12-21T10:00:02Z",
        "action": "add",
        "group": GROUP,
        "member": MEMBER,
        "decision_ref": "certificationCase:1",
    }


def test_the_stored_line_becomes_a_normalized_record() -> None:
    record, event_id = ad_record("dc01", line(7, event_id=4733))
    assert event_id == "4733"
    assert record == {
        "source_kind": "ad",
        "source_id": "dc01:7",
        "event_time": "2026-12-21T10:00:00.123456+00:00",
        "action": "remove",
        "group": GROUP,
        "member": MEMBER,
        "actor": SVC,
        "host": "dc01",
        "record_id": 7,
    }


def test_an_approved_change_sends_a_heartbeat_and_no_alert(cfg: Config) -> None:
    write_audit(cfg, approval())
    lab = Lab(line())
    assert run_once(cfg, LATER, lab)["AUTHORIZED"] == 1
    assert lab.posts == []
    assert lab.beats[0]["stream"]["source"] == "correlator"


@pytest.mark.parametrize(
    ("actor", "verdict"), [(ADMIN, "UNAUTHORIZED_ACTOR"), (SVC, "UNMATCHED_SERVICE_ACCOUNT")]
)
def test_an_unapproved_change_alerts_with_the_agreed_labels(
    cfg: Config, actor: str, verdict: str
) -> None:
    write_audit(cfg)
    lab = Lab(line(actor=actor))
    run_once(cfg, LATER, lab)
    ((alert,),) = lab.posts
    assert alert["labels"] == {
        "alertname": "UnauthorizedAccessChange",
        "verdict": verdict,
        "severity": "critical",
        "host": "dc01",
        "event_id": "4728",
        "event_record_id": "1",
        "target_sid": GROUP,
        "member_sid": MEMBER,
    }
    assert alert["startsAt"].startswith("2026-12-21T10:00:00")


@pytest.mark.parametrize("content", [None, "{", "[]", '{"records": [], "rejected": []}'])
def test_an_audit_that_cannot_be_trusted_alerts_as_incomplete(
    cfg: Config, content: str | None
) -> None:
    if content is not None:
        cfg.audit.write_text(content)
    assert load_audit(cfg.audit).readable is False
    lab = Lab(line())
    assert run_once(cfg, LATER, lab)["INCOMPLETE_EVIDENCE"] == 1
    assert lab.posts[0][0]["labels"]["verdict"] == "INCOMPLETE_EVIDENCE"


def test_a_rejected_audit_row_keeps_the_verdict_open(cfg: Config) -> None:
    write_audit(cfg)
    data = json.loads(cfg.audit.read_text()) | {"rejected": [{"event": "e", "reason": "r"}]}
    cfg.audit.write_text(json.dumps(data))
    assert run_once(cfg, LATER, Lab(line()))["INCOMPLETE_EVIDENCE"] == 1


def test_late_evidence_closes_the_incomplete_alert(cfg: Config) -> None:
    lab = Lab(line())
    run_once(cfg, LATER, lab)
    write_audit(cfg, approval())
    after = LATER + timedelta(minutes=1)
    assert run_once(cfg, after, lab)["open_alerts"] == 0
    assert datetime.fromisoformat(lab.posts[1][0]["endsAt"]) == after
    run_once(cfg, after + timedelta(minutes=1), lab)
    assert len(lab.posts) == 2


def test_an_alert_survives_an_alertmanager_outage_without_a_heartbeat(cfg: Config) -> None:
    write_audit(cfg)
    lab = Lab(line(actor=ADMIN))
    lab.alertmanager_up = False
    with pytest.raises(DetectError):
        run_once(cfg, LATER, lab)
    assert lab.beats == []
    lab.alertmanager_up, lab.lines = True, []
    run_once(cfg, LATER + timedelta(minutes=1), lab)
    assert lab.posts[0][0]["labels"]["event_record_id"] == "1"
    assert len(lab.beats) == 1


def test_an_alert_outlives_an_alertmanager_outage_of_more_than_a_day(cfg: Config) -> None:
    write_audit(cfg)
    lab = Lab(line(actor=ADMIN))
    lab.alertmanager_up = False
    with pytest.raises(DetectError):
        run_once(cfg, LATER, lab)
    lab.alertmanager_up, lab.lines = True, []
    back = LATER + timedelta(hours=30)
    run_once(cfg, back, lab)
    assert [a["labels"]["event_record_id"] for a in lab.posts[0]] == ["1"]
    assert datetime.fromisoformat(lab.posts[0][0]["endsAt"]) > back


def test_an_alert_closed_during_the_outage_is_not_reopened(cfg: Config) -> None:
    write_audit(cfg, to=T0)
    lab = Lab(line())
    lab.alertmanager_up = False
    with pytest.raises(DetectError):
        run_once(cfg, LATER, lab)
    write_audit(cfg, approval())
    with pytest.raises(DetectError):
        run_once(cfg, LATER + timedelta(minutes=1), lab)
    lab.alertmanager_up, lab.lines = True, []
    back = LATER + timedelta(minutes=2)
    run_once(cfg, back, lab)
    assert all(datetime.fromisoformat(a["endsAt"]) <= back for post in lab.posts for a in post)


def test_a_delivered_alert_keeps_its_end_time(cfg: Config) -> None:
    write_audit(cfg)
    lab = Lab(line(actor=ADMIN))
    run_once(cfg, LATER, lab)
    run_once(cfg, LATER + timedelta(hours=1), lab)
    assert lab.posts[0][0]["endsAt"] == lab.posts[1][0]["endsAt"]


def test_open_alerts_are_sent_again_with_the_same_identity(cfg: Config) -> None:
    write_audit(cfg)
    lab = Lab(line(actor=ADMIN))
    run_once(cfg, LATER, lab)
    run_once(cfg, LATER + timedelta(minutes=1), lab)
    assert lab.posts[0] == lab.posts[1]
    assert run_once(cfg, LATER + timedelta(hours=25), Lab())["open_alerts"] == 0


def test_an_approval_is_not_reused_by_a_later_run(cfg: Config) -> None:
    write_audit(cfg, approval())
    lab = Lab(line(1))
    run_once(cfg, LATER, lab)
    lab.lines.append(line(2))
    assert run_once(cfg, LATER, lab)["UNMATCHED_SERVICE_ACCOUNT"] == 1
    assert [a["labels"]["event_record_id"] for a in lab.posts[0]] == ["2"]


def test_an_approved_change_stays_approved_when_the_export_moves_on(cfg: Config) -> None:
    write_audit(cfg, approval())
    lab = Lab(line())
    run_once(cfg, LATER, lab)
    cfg.audit.unlink()
    run_once(cfg, LATER, lab)
    assert lab.posts == []


def test_unwatched_groups_are_counted_not_judged(cfg: Config) -> None:
    write_audit(cfg)
    watched = Config(**{f: getattr(cfg, f) for f in cfg.__slots__} | {"watch": frozenset({GROUP})})
    lab = Lab(line(1, actor=ADMIN, group=OTHER_GROUP), line(2, actor=ADMIN))
    result = run_once(watched, LATER, lab)
    assert (result["out_of_scope"], result["UNAUTHORIZED_ACTOR"]) == (1, 1)


@pytest.mark.parametrize("bad", [line(3, actor="-"), "not json", "{}"])
def test_an_unreadable_change_is_reported_as_a_collection_problem(cfg: Config, bad: str) -> None:
    write_audit(cfg)
    lab = Lab(bad)
    assert run_once(cfg, LATER, lab)["unreadable"] == 1
    labels = lab.posts[0][0]["labels"]
    assert (labels["alertname"], labels["category"]) == ("AccessChangeUnreadable", "collection")


def test_a_full_page_from_loki_fails_the_run(cfg: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(detect, "QUERY_LIMIT", 2)
    lab = Lab(line(1), line(2))
    with pytest.raises(DetectError, match="limit"):
        run_once(cfg, LATER, lab)
    assert lab.beats == []


def test_a_damaged_state_file_stops_the_run(cfg: Config) -> None:
    cfg.state.write_text("{")
    with pytest.raises(ValueError):
        run_once(cfg, LATER, Lab())


def test_the_command_fails_when_loki_is_down(cfg: Config, capsys: pytest.CaptureFixture) -> None:
    argv = ["--loki", "http://127.0.0.1:9", "--alertmanager", "http://127.0.0.1:9"]
    argv += ["--audit", str(cfg.audit), "--state", str(cfg.state)]
    argv += ["--service-account", SVC, "--clock-offset", "3"]
    assert main(argv) == 1
    assert "run failed" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("since", "expected"),
    [
        (None, LATER - detect.LOOKBACK),
        (T0, T0),
        (LATER - timedelta(days=3), LATER - detect.LOOKBACK),
    ],
)
def test_since_only_ever_shortens_the_lookback(
    cfg: Config, since: datetime | None, expected: datetime
) -> None:
    write_audit(cfg)
    asked: list[str] = []
    lab = Lab()

    def spy(method: str, url: str, **kwargs):
        asked.append(url)
        return lab(method, url, **kwargs)

    run_once(replace(cfg, since=since), LATER, spy)
    assert f"start={int(expected.timestamp() * 1e9)}&" in asked[0]
