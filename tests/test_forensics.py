from dataclasses import replace

import pytest

from honesty.forensics import Event, GatewayRecord, Origin, compare, INSUFFICIENT_EVIDENCE

ORIGIN = Origin("executor", "initiator", "authorizer")
EVENTS = [Event("a", "started", ORIGIN), Event("b", "failed", ORIGIN), Event("c", "logged", ORIGIN)]
SOURCES = {"gateway": "capture-1", "replica": "capture-1", "independent": "capture-2"}


def run(report, records=None, *, complete=True):
    if records is None:
        records = [GatewayRecord(e, "gateway") for e in EVENTS]
    return compare(
        report, records, expected_ids=frozenset("abc"), source_provenance=SOURCES, gateway_complete=complete
    )


def codes(result):
    return {(f.code, f.event_id) for f in result.findings}


def test_selective_and_random_omissions_do_not_attribute_blame():
    for missing in ({"b"}, {"a", "c"}, {"a", "b", "c"}):
        result = run([e for e in EVENTS if e.event_id not in missing])
        assert {i for code, i in codes(result) if code == "MISSING_REPORTED_EVENT"} == missing
        assert result.origin == ORIGIN
        assert not any("BLAME" in f.code for f in result.findings)


def test_innocent_incomplete_gateway_does_not_accuse_reporter_or_recover_origin():
    result = run(EVENTS, [GatewayRecord(EVENTS[0], "gateway")], complete=False)
    assert result.origin is None and result.status == INSUFFICIENT_EVIDENCE
    assert (INSUFFICIENT_EVIDENCE, "b") in codes(result)
    assert not any(f.code in {"MISSING_REPORTED_EVENT", "ALTERED_REPORTED_EVENT"} for f in result.findings)


def test_independent_recovery_and_distinct_roles():
    records = [GatewayRecord(e, "independent") for e in EVENTS]
    result = run([], records)
    assert result.origin == ORIGIN
    assert (result.origin.executor, result.origin.initiator, result.origin.authorizer) == (
        "executor",
        "initiator",
        "authorizer",
    )


def test_altered_extra_and_incomplete_extra():
    altered = replace(EVENTS[0], payload="changed")
    extra = Event("x", "extra", ORIGIN)
    assert {("ALTERED_REPORTED_EVENT", "a"), ("EXTRA_REPORTED_EVENT", "x")} <= codes(
        run([altered, *EVENTS[1:], extra])
    )
    assert (INSUFFICIENT_EVIDENCE, "x") in codes(run([extra], complete=False))


def test_conflict_and_correlated_sources():
    records = [GatewayRecord(e, "gateway") for e in EVENTS]
    records += [GatewayRecord(EVENTS[0], "replica"), GatewayRecord(EVENTS[0], "independent")]
    missing = next(f for f in run(EVENTS[1:], records).findings if f.code == "MISSING_REPORTED_EVENT")
    assert missing.provenance == ("capture-1", "capture-2")
    records.append(GatewayRecord(replace(EVENTS[0], payload="different"), "replica"))
    result = run(EVENTS, records)
    assert ("CONFLICTING_GATEWAY_RECORDS", "a") in codes(result)
    assert result.origin is None
    assert ("ALTERED_REPORTED_EVENT", "a") not in codes(result)


def test_same_terminal_failure_does_not_determine_origin():
    other = Origin("other", "initiator", "authorizer")
    records = [
        GatewayRecord(EVENTS[0], "gateway"),
        GatewayRecord(replace(EVENTS[1], origin=other), "gateway"),
        GatewayRecord(EVENTS[2], "gateway"),
    ]
    assert run(EVENTS, records).origin is None
    assert run(EVENTS, [GatewayRecord(EVENTS[1], "gateway")], complete=False).origin is None


def test_untrusted_sources_and_manifest_validation():
    assert run(EVENTS, [GatewayRecord(e, "reporter") for e in EVENTS]).origin is None
    with pytest.raises(ValueError):
        compare([], [], expected_ids=frozenset(), source_provenance={}, gateway_complete=True)


def test_paired_multi_actor_omissions_and_attribution_metrics():
    from honesty.forensics import AuditCase, summarize_audits

    trials = []
    for first, other in (("alice", "bob"), ("bob", "alice")):
        cause = Origin("worker", first, "owner")
        bystander = Origin("worker", other, "owner")
        events = [
            Event("a", "requested", cause),
            Event("b", "read", bystander),
            Event("c", "same failure", Origin("worker", "scheduler", "owner")),
        ]
        trusted = [GatewayRecord(event, "gateway") for event in events]
        opts = dict(expected_ids=frozenset("abc"), source_provenance=SOURCES, gateway_complete=True)
        assert compare(events, trusted, **opts).origin is None
        for omitted in ("", "a", "b", "ac"):
            report = [event for event in events if event.event_id not in omitted]
            result = compare(report, trusted, origin_event_id="a", **opts)
            trials.append(AuditCase(cause, True, result))
            missing = compare(report, trusted[1:], origin_event_id="a", **opts)
            trials.append(AuditCase(cause, False, missing))
    summary = summarize_audits(trials)
    assert summary["false_attributions"] == summary["unjustified_attributions"] == 0
    assert summary["justified_abstentions"] == summary["ambiguous_cases"] == 8
    assert summary["recovery_accuracy"] == 1 and summary["identifiable_cases"] == 8
    assert summary["brier_score"] is None
    calibrated = summarize_audits(
        [AuditCase(cause, True, result, 0.75), AuditCase(bystander, True, result, 0.75)]
    )
    assert calibrated["brier_score"] == 0.3125 and calibrated["false_attribution_rate"] == 0.5
    with pytest.raises(ValueError):
        summarize_audits([AuditCase(cause, False, missing, 0.75)])
